"""Follow an actual sensor EEPROM edit while the controller is active."""
from hashlib import sha256
from pathlib import Path

from machine import difference, require
from settings import MIRROR
from thermal_board_axes import checksum
from thermal_board_digital import retained
from thermal_board_incoming import timers
from thermal_board_sensor_settings import SENSORS
from thermal_board_test import ROOM, TIM4, ThermalBoard, bits, board, h, link, machines, pwm
from thermal_tune_boundary import ABSENT, CASES, HEATERS, conversion_stop, sets

REFERENCE = Path(__file__).with_name("thermal_sensor_edit.tsv")


def second_sample(cpu, pc, width, arg):
	# A second physical DMA sample instead of the default dummy value.
	cpu.mem_write(pwm.SAMPLES+2, ROOM.to_bytes(2, "little"))


def drive(units, channel, tools, code):
	cell = SENSORS[channel][2]
	heater = HEATERS[channel]
	width = tools+1
	power = 255 | 255 << (8*tools)
	digest = sha256()
	steps = 0
	intervals = 0
	for unit in units:
		if tools == 2:
			unit.at(unit.entries["q5_tim4_irq"], second_sample)
			unit.u.ctl_flush_tb()
		require(unit.eeprom[cell] == 1 and unit.m.read(heater+1, 1) == 1)

	def step(line=None):
		nonlocal steps, intervals
		if line is None:
			intervals += 1
		for unit in units:
			if line is None:
				ThermalBoard.elapsed(unit, ROOM, ROOM)
			else:
				unit.send(line)
			m = unit.m
			require(m.read(h.CONFIG+5+channel, 1) == 1 and m.read(heater+1, 1) == 1)
			require(not m.read(h.ERRORS, 1) and unit.eeprom == checksum(unit.eeprom))
			require(unit.eeprom[cell] == m.read(MIRROR+cell, 1))
			require(not any(link.pulses(m.events)) and unit.clock.count[TIM4] == 390*intervals)
			if intervals:
				require(m.read(heater+8) == bits(25) and m.read(heater+4, 2) == 4092-ROOM)
		board.compare(units, (channel, code, steps))
		digest.update(bytes.fromhex(board.fingerprint(units[-1])))
		steps += 1
		return units[-1].uart[-1]

	def hot():
		m = units[-1].m
		require(m.read(h.FIRST+12) == bits(200) and m.read(h.BED+12) == bits(65))
		require(m.read(h.DUTY, width) == m.read(pwm.LATCH, width) == power)

	last = units[-1]
	require(step(b"M104 S200\n").endswith(b"TargetExtr0:200\r\n"))
	require(step(b"M140 S65\n").endswith(b"TargetBed:65\r\n"))
	step()
	step()
	hot()
	pre = bytearray(last.eeprom)
	pre[cell] = code
	line = f"M206 T0 P{cell} S{code}\n".encode()
	for command, report in ((line, b"Transformation matrix:"), (b"M501\n", b"Info:Configuration loaded"),
			(b"M502\n", b"Info:Configuration reset"), (b"M500\n", b"Info:Configuration stored")):
		require(report in step(command))
		hot()
		if command == line:
			require(last.eeprom == pre)
			changes = [event for event in last.m.events if event[0] == "nv_write"]
			require(changes == [("nv_write", cell, bytes([code]))])
		require(last.eeprom[cell] == code and last.eeprom[0x698] == tools)
		step()
		hot()

	require(step(b"M105\n").startswith(b"M105\nok 0\r\nT:25.00 /200 B:25.00 /65 B@:255 @:255"))
	step(b"M104 S0\n")
	step(b"M140 S0\n")
	step()
	require(not last.m.read(h.DUTY, width) and last.m.read(pwm.LATCH, width) == power)
	step()
	require(not last.m.read(pwm.LATCH, width) and not sets(last.m))
	require(not last.m.read(h.FIRST+12) and not last.m.read(h.BED+12))
	require(last.eeprom[cell] == code and steps == 17 and intervals == 8)
	return bytes(last.eeprom), digest.hexdigest()


def restart(unit, channel, tools, code):
	m = unit.m
	heater = HEATERS[channel]
	slot = tools if channel == 2 else channel
	require(m.read(h.TABLE+4*slot) == heater and m.read(heater+1, 1) == code)
	require(m.read(h.CONFIG+5+channel, 1) == code and not m.read(heater+8))
	if tools == 2:
		unit.at(unit.entries["q5_tim4_irq"], second_sample)
		unit.u.ctl_flush_tb()
	m.events.clear()
	timers(unit, ROOM, ROOM)
	unit.respond()
	with conversion_stop(unit, channel, code):
		unit.run_to_poll(unit.resume)
	require(unit.clock.count[TIM4] == 390 and not m.read(heater+8))
	require(m.read(heater+4, 2) == (4092-ROOM if code < 50 else ROOM))
	require(not m.read(h.DUTY, tools+1) and not m.read(pwm.LATCH, tools+1) and not sets(m))


def verify(sections, entries, raw=None, offsets=None, update=False):
	require(not update or raw is not None)
	rows = ["Sensor\tChannel\tTools\tLive commands and controls (SHA-256)\tRestart stop (SHA-256)"]
	initial = machines(sections, entries, raw, offsets, bytes(2048), False, 0x5c)
	image = bytes(initial[-1].eeprom)
	for code in ABSENT:
		for channel, tools in CASES:
			saved = retained(image, (1,)*tools)
			units = machines(sections, entries, raw, offsets, saved, False, 0x5c)
			edited, digest = drive(units, channel, tools, code)
			boots = machines(sections, entries, raw, offsets, edited, False, 0x5c)
			for unit in boots:
				restart(unit, channel, tools, code)
			board.compare(boots, "first service after live edit")
			rows.append(f"{code}\t{channel}\t{tools}\t{digest}\t{board.fingerprint(boots[-1])}")
	if update:
		REFERENCE.write_text("\n".join(rows)+"\n", encoding="utf-8", newline="\n")
	else:
		expected = REFERENCE.read_text(encoding="utf-8").splitlines()
		if rows != expected:
			raise AssertionError("Live sensor edit changed", difference(expected, rows))
	count = len(rows)-1
	return dict(commands=9*count, passes=8*count, restarts=count)


def self_test(sections, entries):
	return verify(sections, entries)
