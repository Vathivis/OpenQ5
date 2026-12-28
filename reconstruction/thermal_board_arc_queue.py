"""Follow the extrusion targets as the controller services a long arc."""
from pathlib import Path

from machine import require
from thermal_board_arcs import E, position, move
from thermal_board_display_interrupt import FaultRecord, run_timers
from thermal_board_profile import check_profile, profile, settings
from thermal_board_test import ROOM, TIM4, bits, h, link, periodic

REFERENCE = Path(__file__).with_name("thermal_board_arc_queue.tsv")
DEST = link.line.DEST+12


def instrument(unit, mode):
	unit.segments = []
	unit.pauses = 0

	def advance(b):
		m = b.m
		if not m.read(link.motor.COUNT):
			return
		require(b.pauses < 40)
		b.pauses += 1
		samples = (680, ROOM)
		if mode == "fault":
			samples = (4092, 0)
		elif mode == "cool" and b.clock.count[TIM4] < 2340:
			samples = (744, ROOM)
		run_timers(b, 156, samples)

	def segment(cpu, pc, width, user):
		m = unit.m
		line = (m.read(E), m.read(DEST), m.read(h.FIRST+8), m.read(h.DEBUG, 1))
		unit.segments.append(line)
		m.events.append(("arc destination", unit.clock.count[TIM4], *line))

	# Observe the real queue entry. The existing scheduling helper stops
	# outside the emulator before each call and resumes at that same PC.
	unit.at(unit.entries["q5_delta_queue"], segment)
	unit.before("receive_commands", advance)


def circle(t, image, mode):
	settings(t, image)
	m = t.m
	require(not t.send("M83"))
	require(not t.control(680, ROOM))
	warm = m.read(h.FIRST+8)
	require(warm > bits(175))
	for unit in t.boards:
		instrument(unit, mode)
	reply = t.send("G2 X0 Y0 I5 J0 E1 F3600")
	fault = mode == "fault"
	planned = 118 if fault else 367
	require(t.pulses() == (1026 if fault else 1028, 954, 990, planned))
	require(m.read(E) == planned and m.read(periodic.DUE, 1))
	require(not m.read(link.motor.COUNT))
	for b in t.boards:
		require(b.segments == t.unit.segments and len(b.segments) == 31 and b.pauses == 23)
		# Compare the per-segment destinations and the final total. The
		# third case never resumes E after a controller shutdown.
		deltas = [dest-start for start, dest, _, _ in b.segments]
		require(sum(deltas) == planned)
		if mode == "warm":
			require(all(11 <= n <= 12 for n in deltas))
			require(all(deg == warm for _, _, deg, _ in b.segments))
		else:
			require(sum(deltas[:10]) == 118 and deltas[10:23] == [0]*13)
			if fault:
				require(deltas[23:] == [0]*8 and b.segments[-1][-1] == 14)
			else:
				require(deltas[23] == 166 and sum(deltas[24:]) == 83)
				require(all(deg == bits(170) for _, _, deg, _ in b.segments[10:23]))
				require(b.segments[23] == (118, 284, warm, 6))
	require(t.unit.visits["q5_plan_queue"] == 31 and t.unit.visits["q5_sine_phase_single"] == 2)
	if fault:
		require(b"Disabling all heaters" in reply and m.read(h.ERRORS, 1) == 10)
		require(m.read(h.DEBUG, 1) == 14 and not m.read(h.DUTY, 2))
		position(t, 0, "0.3215")
		require(t.send("M105") == b"T:-50.88 /0 B:500.00 /0 B@:0 @:0\r\n")
	else:
		require(not reply and m.read(h.DEBUG, 1) == 6 and not m.read(h.ERRORS, 1))
		position(t, 0, "1.0000")
		require(t.send("M105") == b"T:175.20 /0 B:25.00 /0 B@:0 @:0\r\n")
	steps = 0 if fault else 36
	move(t, "G1 E0.1 F600", (0, 0, 0, steps), planned+steps)
	position(t, 0, "0.3215" if fault else "1.0981")
	require(not t.unit.writes)


def verify(sections, entries, raw=None, offsets=None, update=False):
	record = FaultRecord(sections, entries, raw, offsets)
	image = profile(record)
	for mode in ("warm", "cool", "fault"):
		with record.connected(0, mode, image) as t:
			circle(t, image, mode)
	return record.finish(REFERENCE, update)


def self_test(sections, entries):
	return verify(sections, entries)
