"""Stop the first board conversion at each of the absent sensor rows."""
from pathlib import Path
from struct import unpack_from

from unicorn import arm_const as arm

from machine import FLASH, REGS, require
from reports import output
from thermal_board_digital import retained
from thermal_board_display_interrupt import FaultRecord, run_timers
from thermal_board_profile import profile
from thermal_board_sensor_settings import check_profile
from thermal_board_test import ROOM, TIM4, bits, h, periodic, pwm
from thermal_missing_sensor_test import HEATERS
from thermal_sensor_test import ABSENT

REFERENCE = Path(__file__).with_name("thermal_board_missing.tsv")


def absent_rows(raw):
	# The two stock readers index the same table with different offsets.
	pointers = unpack_from("<14I", raw, 0x30554)
	lengths = raw[0x3058c:0x3059a]
	require([i for i, pointer in enumerate(pointers) if not pointer] == [4, 5, 6])
	for kind in ABSENT:
		i = kind-(1 if kind < 50 else 46)
		require(pointers[i] == lengths[i] == 0)


def stop(unit, channel, kind):
	m = unit.m
	heater = HEATERS[channel]
	seen = []
	read = unit.entries["q5_read_temperature"]
	require(all(start >= FLASH+0x8000 for start, _, _ in unit.u.mem_regions()))
	if unit.original:
		points = [FLASH+(0x30396 if kind < 50 else 0x30428)]
	else:
		last = min(pc for pc in unit.entries.values() if pc > read)
		# Locate the Thumb UDF in this build. Never run through it.
		points = [pc for pc in range(read, last, 2) if m.read(pc+1, 1) == 0xde]
		require(points)

	def reached(cpu, pc, width, user):
		m.events.append(("sensor", cpu.reg_read(REGS[0])))

	def gate(cpu, pc, width, user):
		if unit.original:
			if cpu.reg_read(REGS[6]) != heater:
				require(cpu.reg_read(REGS[2]) >= FLASH+0x8000)
				return
			require(width == 4 and cpu.reg_read(REGS[2]) == 0)
			require(cpu.reg_read(REGS[4]) == kind-(1 if kind < 50 else 46))
		else:
			require(cpu.mem_read(pc+1, 1)[0] == 0xde)
		seen.append(pc)
		cpu.emu_stop()

	unit.at(read, reached)
	for pc in points:
		unit.at(pc, gate)
	unit.u.ctl_flush_tb()
	m.events.clear()
	run_timers(unit, 390, (744, ROOM))
	require(unit.clock.count[TIM4] == 390 and m.read(periodic.DUE, 1))
	require(not m.read(heater+4, 8))
	unit.respond()
	unit.paused = False
	unit.u.emu_start(unit.resume, 0, **unit.limits)
	require(not unit.paused and seen == [unit.u.reg_read(arm.UC_ARM_REG_PC)])
	require(m.events[-1] == ("sensor", heater))
	require(not any(m.inputs.values()) and not unit.writes)
	unit.uart.append(output(m))


def boundary(t, channel, kind):
	m = t.m
	heater = HEATERS[channel]
	count = 3 if channel == 1 else 2
	require(m.read(h.DERIVED+0x14, 1) == count)
	require(m.read(h.CONFIG+5+channel, 1) == m.read(heater+1, 1) == kind)
	require(m.read(heater+2, 1) == min(channel, 1))
	require(t.send("M105").startswith(b"T:0.00 /0 B:0.00 /0 B@:0 @:0"))
	for unit in t.boards:
		stop(unit, channel, kind)
	require(not t.check("conversion boundary"))
	index = m.read(heater+2, 1)
	adc = (744, 12, ROOM)[channel]
	require(m.read(pwm.FILTERED+2*index, 2) == adc)
	require(m.read(heater+4, 2) == (4092-adc if kind < 50 else adc))
	require(not m.read(heater+8) and not m.read(h.ERRORS, 1))
	require(not m.read(h.DUTY, count) and not m.read(pwm.LATCH, count))
	require(not m.read(periodic.DUE, 1))
	if channel:
		require(m.read(h.FIRST+8) == bits(170))
	if channel != 2:
		require(not m.read(h.BED+4, 8))


def verify(sections, entries, raw=None, offsets=None, update=False):
	if raw is not None:
		absent_rows(raw)
	record = FaultRecord(sections, entries, raw, offsets)
	image = profile(record)
	# Exercise both sensor dispatch paths in each of the three positions.
	# The full matrix is covered separately in thermal_missing_sensor_test.
	for kind, channel in zip(ABSENT, (0, 1, 2, 2, 1, 0), strict=True):
		tools = ((kind,), (1, kind), (1,))[channel]
		saved = retained(image, tools, kind if channel == 2 else 1)
		with record.connected(channel, f"missing {kind}", saved) as t:
			boundary(t, channel, kind)
	result = record.finish(REFERENCE, update)
	result["stops"] = len(ABSENT)
	return result


def self_test(sections, entries):
	return verify(sections, entries)
