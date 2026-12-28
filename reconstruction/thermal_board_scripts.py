"""Exercise the two default tool scripts and independent RAM-provided scripts."""
from pathlib import Path
from struct import pack

from machine import FLASH, REGS, require
from thermal_board_axes import MOTION, TOOLS
from thermal_board_config import SettingsRecord
from thermal_board_test import bits, h

REFERENCE = Path(__file__).with_name("thermal_board_scripts.tsv")
EMPTY = 0x08038330
ACTIVE = 0x20001748
SCRIPTS = 0x2000d000
INPUTS = (b"M220 S97", b"M220 S113\n;note\nM221 S111", b"M221 S123", b"M220 S102")


def observe(unit):
	def enter(cpu, pc, width, user):
		arg = cpu.reg_read(REGS[0])
		tool = unit.m.read(ACTIVE)
		unit.m.events.append(("tool script", tool, arg))

	for i in range(2):
		for pos in (0x88, 0x8c):
			require(unit.m.read(TOOLS+0x9c*i+pos) == EMPTY)
	unit.at(unit.entries["q5_ascii_command"], enter)
	unit.u.ctl_flush_tb()


def change(t, request, new, speed=100, flow=100, text=b"", custom=False):
	old = t.m.read(ACTIVE)
	current = TOOLS+0x9c*new
	expected = []
	if old != current:
		leave = t.m.read(old+0x8c)
		enter = t.m.read(current+0x88)
		expected = [("tool script", old, leave), ("tool script", current, enter)]
		require((leave != EMPTY and enter != EMPTY) == custom)
	response = t.send(f"T{request}")
	lines = f"SelectExtruder:{new}\r\n".encode() + (text or f"FlowMultiply:{flow}\r\n".encode())
	require(response == lines, request, response)
	for unit in t.boards:
		require([e for e in unit.m.events if e[0] == "tool script"] == expected)
	m = t.m
	require(m.read(ACTIVE) == current and m.read(MOTION+0x38) == bits(311+new))
	require(m.read(MOTION+0xb8) == bits(171+new))
	for pos in (0x58, 0x68):
		require(m.read(MOTION+pos) == bits(921+new))
	for pos in (0x78, 0x88):
		require(m.read(MOTION+pos) == (311+new)*(921+new))
	require(m.read(MOTION+0x1b0) == speed and m.read(MOTION+0x1b4) == flow)
	require(not m.read(h.DUTY, 3) and t.pulses() == (0, 0, 0, 0))


def exercise(t):
	for unit in t.boards:
		observe(unit)
	initial = bytes(t.unit.eeprom)
	for request, new in ((0, 0), (1, 1), (1, 1), (2, 0), (255, 0), (1, 1), (0, 0)):
		change(t, request, new)
	require(t.unit.visits["q5_ascii_command"] == 8)
	# Install four synthetic RAM scripts outside the globals and the
	# active stack. Neither application needs copied stock strings.
	for unit in t.boards:
		require(unit.stack > SCRIPTS+0x1000)
		for i, data in enumerate(INPUTS):
			slot = TOOLS+0x9c*(i//2)+0x88+4*(i%2)
			unit.m.write(SCRIPTS+0x40*i, data+b"\0")
			unit.m.write(slot, SCRIPTS+0x40*i)
	change(t, 1, 1, 113, 123,
		b"SpeedMultiply:113\r\nFlowMultiply:111\r\nFlowMultiply:111\r\nFlowMultiply:123\r\n", True)
	change(t, 1, 1, 113, 123)
	change(t, 0, 0, 97, 123, b"SpeedMultiply:102\r\nFlowMultiply:123\r\nSpeedMultiply:97\r\n", True)
	change(t, 0, 0, 97, 123)
	require(t.unit.visits["q5_ascii_command"] == 12)
	for unit in t.boards:
		for i, data in enumerate(INPUTS):
			require(unit.u.mem_read(SCRIPTS+0x40*i, len(data)+1) == data+b"\0")
	require(t.send("M105") == b"T:0.00 /0 B:0.00 /0 B@:0 @:0 T0:0.00 /0 @0:0 T1:0.00 /0 @1:0\r\n")
	require(t.unit.eeprom == initial)


def verify(sections, entries, raw=None, offsets=None, update=False):
	if raw is not None:
		require(EMPTY-FLASH >= 0x8000 and raw[EMPTY-FLASH] == 0)
	record = SettingsRecord(sections, entries, raw, offsets)
	for delta in (False, True):
		# Supply a second tool at the missing config input with unique
		# scale, feedrate and acceleration on each tool.
		inputs = ((0x220, bytes([3*delta])), (0x290, b"\x02"), (0x228, pack("<5f", 76, 78, 80, 311, 312)),
			(0x248, pack("<2f", 171, 172)), (0x25c, pack("<2f", 921, 922)))
		t = record.boot("delta" if delta else "cartesian", updates=inputs, delta=delta)
		exercise(t)
	return record.finish(REFERENCE, update)


def self_test(sections, entries):
	return verify(sections, entries)
