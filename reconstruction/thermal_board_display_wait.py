"""Check blocking heater commands across a home-page temperature update."""
from pathlib import Path
from struct import unpack

from machine import require
from thermal_board_eeprom import DeviceRecord, ROOM, TIM4, h, periodic, pwm
from thermal_board_incoming import PENDING, SLOT, timers
from thermal_board_test import bits

REFERENCE = Path(__file__).with_name("thermal_board_display_wait.tsv")


def capture(unit):
	m = unit.m
	temp = unpack("<f", m.cpu.mem_read(h.FIRST+8, 4))[0]
	return m.read(h.TICK), round(temp*100), m.read(h.DUTY, 2), m.read(pwm.FILTERED, 2)


def install(unit, command, first):
	unit.trace = []
	unit.trailing = unit.polls = 0

	def advance(b):
		# The command stays pending through all wait-loop iterations.
		# Only the normal touch poll advances time, never either of the
		# two follow-up polls in a completed heater service.
		b.polls += 1
		require(b.polls <= 120)
		m = b.m
		if not m.read(PENDING, 1) or m.read(SLOT+6, 2) != command:
			return
		if b.trailing:
			b.trailing -= 1
			return
		if m.read(periodic.COUNT, 1):
			return
		index = first+len(b.trace)
		require(index < 32)
		b.trace.append(capture(b))
		b.trailing = 2
		timers(b, 1072 if index < 16 else 1008, ROOM)

	unit.before("touch_map", advance)


def report(value, target, power=0):
	return f"T:{value//100}.{value%100:02d} /{target} B:25.00 /0 B@:0 @:{power}\r\n".encode()


def expected(index):
	when = 500+index*390*21109//72000
	if index > 16:
		return when, 15335, 0, 1008
	return when, {5: 15176, 15: 15076}.get(index, 14976), 0, 1072


def wait(trial, command, target, first, last):
	m = trial.m
	auto = command == 116 and target == 152
	if auto:
		require(not trial.send("M203 S1"))
	prefix = f"TargetExtr0:{target}\r\n".encode()
	if command == 116:
		require(trial.send(f"M104 S{target}") == prefix)
	for index in range(1, first+1):
		# Without a preceding serial command the receiver's first
		# one-second idle notice occurs at the first page update.
		idle = b"wait\r\n" if command == 109 and index == 5 else b""
		require(trial.control(1072, ROOM) == idle)
		require(capture(trial.unit) == expected(index))
	for unit in trial.boards:
		install(unit, command, first)

	response = trial.send("M116" if command == 116 else f"M109 S{target}")
	output = prefix if command == 109 else b""
	if auto or last >= 13 and first == 1:
		output += report(14976, target)
	if last == 25:
		output += report(15335, target)
	require(response == output, response, output)
	trace = [expected(i) for i in range(first, last)]
	for unit in trial.boards:
		require(unit.trace == trace and not unit.trailing, unit.trace, trace)
		require(capture(unit) == expected(last), capture(unit), expected(last))
		require(unit.clock.count[TIM4] == 390*last and not unit.writes)
	require(not m.read(PENDING, 1) and m.read(h.FIRST+12) == bits(target))
	require(trial.send("M105") == report(expected(last)[1], target))
	if last in (5, 15):
		require(not trial.control(1072, ROOM))
		# Only the late M109 installs a new target after the initial
		# redraw. Its first controller update requests power 230.
		power = 230 if command == 109 else 0
		require(m.read(h.DUTY, 2) == power)
		require(trial.send("M105") == report(14976, target, power))


def verify(sections, entries, raw=None, offsets=None, update=False):
	record = DeviceRecord(sections, entries, raw, offsets)
	# Command, target, interval before the wait and interval on return.
	for command, target, first, last in (
			(116, 152, 1, 5), (116, 151, 5, 5), (116, 151, 6, 15),
			(109, 152, 1, 13), (109, 152, 5, 5),
			(116, 153, 1, 17), (109, 153, 1, 25)):
		with record.connected(0, f"M{command} S{target} after {first}") as trial:
			wait(trial, command, target, first, last)
	return record.finish(REFERENCE, update)


def self_test(sections, entries):
	return verify(sections, entries)
