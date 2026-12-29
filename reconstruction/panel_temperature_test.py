"""Separate screen rounding from the live measurement used for motion."""
from contextlib import ExitStack
from struct import unpack

from card_job_test import ControlPanel, Services
from cold_start import PROFILE, profile_volume
from display_leveling import UI
from machine import REGS, require
from thermal_board_profile import READINGS, supply
from thermal_board_test import ROOM, ThermalBoard, bits, h, link, periodic, pwm
from thermal_tune_boundary import sets


CASES = ((680, 17520, False), *READINGS)
WATCH = (4, 5, 6, 10, 15, 16)


def target(b, count, normal, increment, corrected):
	m = b.m
	supply(b, count)
	b.send(b"M83\n")
	require(b.uart[-1] == b"M83\nok 0\r\n")
	position = 0
	raised = 0
	for period in range(1, 17):
		ThermalBoard.elapsed(b, count, ROOM)
		require(not sets(m) and not any(link.pulses(m.events)))
		require(m.read(pwm.FILTERED, 2) == count and m.read(h.FIRST+4, 2) == 4092-count)
		require(not m.read(pwm.DUTY, 2) and m.read(h.BED+8) == bits(25))
		if period == 1:
			reading = unpack("<f", b.u.mem_read(h.FIRST+8, 4))[0]
			require((reading-int(reading) >= 0.5) == increment)
		added = {5: 2, 15: 1}.get(period, 0) if increment and not corrected else 0
		require(m.read(h.FIRST+8) == bits(reading+added), "Reading changed", count, period)
		if period == 5:
			value = int(reading)+increment if corrected else reading+added
			require(m.read(UI+0x34) == bits(value), count, value)
		if period in WATCH:
			value = normal+100*added
			b.send(b"M105\n")
			line = f"M105\nok 0\r\nT:{value//100}.{value%100:02d} /0 B:25.00 /0 B@:0 @:0\r\n"
			require(b.uart[-1] == line.encode(), count, period, b.uart[-1])
			b.send(b"G1 E0.1 F600\n")
			require(b.uart[-1] == b"G1 E0.1 F600\nok 0\r\n", b.uart[-1])
			steps = 36 if reading+added >= 175 else 0
			position += steps
			raised += bool(steps and reading < 175)
			require(link.pulses(m.events) == (0, 0, 0, steps) and not sets(m), count, period, steps)
			require(m.read(link.line.PLANNED+12) == position and not m.read(periodic.DUE, 1))
	require(b.visits["q5_refresh_screen"] == 3 and b.visits["q5_home_tool_labels"] == 3)
	return reading, raised


def labels(b, reading, increment, corrected):
	# The threshold exercise above uses only the main loop, timer and
	# serial paths. Now enter the three label routines separately. Record
	# their output before the LCD driver processes the text.
	m = b.m
	text = []
	def capture(u, pc, width, slot):
		line = bytes(u.mem_read(u.reg_read(REGS[slot]), 16)).split(b"\0")[0].strip()
		if line:
			text.append(line)

	b.at(b.entries["q5_draw_text_at"], capture, 0)
	b.at(b.entries["q5_set_label"], capture, 1)
	b.u.ctl_flush_tb()
	shown = int(reading)+increment
	for name, args in (("ui_action", (0, 1128, 0)), ("print_tool_labels", ()), ("home_tool_labels", ())):
		text.clear()
		b.call(name, args)
		# Each call sees the previous one's value in the legacy link.
		if not corrected:
			reading += increment
		require(m.read(h.FIRST+8) == bits(reading), name, reading)
		if name == "ui_action":
			require(m.read(UI+0x34) == bits(shown if corrected else reading))
		else:
			expected = shown if corrected else int(reading)
			require(text == [f"{expected}/0".encode()], name, text, expected)


def verify(sections, entries, *, corrected, cases=CASES):
	panel = ControlPanel(sections, entries)
	volume, _ = profile_volume(sections, entries, 7000, PROFILE+b">EXT0_STEPS_PER_MM 367\n")
	raised = 0
	for count, normal, increment in cases:
		b = Services(sections, entries, bytes(2048), True)
		with ExitStack() as stack:
			b.connect(stack, panel, volume, dict(volume.blocks), False)
			b.start(0x5c)
			require(b.m.read(h.CONFIG+0x60) == bits(175) and b.m.read(0x20001f50) == bits(367))
			reading, crossed = target(b, count, normal, increment, corrected)
			raised += crossed
			labels(b, reading, increment, corrected)
			require(not b.calls and b.disk.blocks == volume.blocks)
			b.check()
	if corrected:
		require(not raised)
	return dict(inputs=len(cases), reports=len(cases)*len(WATCH), moves=len(cases)*len(WATCH),
		below_threshold_moves=raised, separate_calls=3*len(cases))
