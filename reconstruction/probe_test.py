"""Compare offsets and simulated probe contacts through the original reporting path."""
from itertools import product
from random import Random
from struct import pack, unpack

from unicorn import arm_const as arm

from machine import require
from thermal_targets_test import bits, TOOLS, TABLE
from kinematics import CONFIG, DERIVED, MIRROR, MOTION
from bed import FLAGS, CELLS
import reports

PLANNED = MOTION+0x8c
TOWER = MOTION+0xc8
OFFSETS = MOTION+0x1c0
CONTACT = MOTION+0x104
REMAINING = MOTION+0x168
SWITCH = MOTION+0x1e8
POINTS = 0x2000cd98
ERR = bits(-888)


def record(m, x, y, z, e):
	sp = m.cpu.reg_read(arm.UC_ARM_REG_SP)
	feed, wait, check, optimize = unpack("<4I", m.cpu.mem_read(sp, 16))
	require((e, wait, optimize) == (0, 1, 1))
	m.events.append(("move", x, y, z, feed, check))
	return check


def command(m, text, *_):
	require(m.string(text) == b"")
	m.events.append(("empty",))


def offsets(pair, rng):
	def approach(m, x, y, z, e):
		require(x == y == e == bits(999999))
		feed = m.read(m.cpu.reg_read(arm.UC_ARM_REG_SP))
		m.events.append(("approach", z, feed))
		return 1

	with pair.intercept("move_to", "probe_move", "ascii_command"):
		for i, (start, script, active, lift, current) in enumerate(product((0, 1), (0, 1, 255), (0, 1),
				(bits(-5), 0, bits(2), bits(18), 0x7f800000, 0x7fc01234),
				(bits(-5), bits(5.1), bits(5.1)+1, bits(23.1), bits(200), 0x7fc00000))):
			pair.reset()
			pair.write(OFFSETS, pack("<3f", 0.5, 0.25, 1.5))
			pair.write(TABLE+0x24, TOOLS if active else 0)
			pair.write(TOOLS+4, pack("<3i", 30, -40, 100))
			pair.write(MIRROR+0x320, pack("<2fI", -4, 6, lift))
			pair.write(MIRROR+0x348, bits(80))
			pair.write(MOTION+0xe0, current)
			pair.write(MOTION+0xc4, bits(50))
			pair.write(MOTION+0x2c, pack("<3f", 80, 80, 100))
			pair.write(MOTION+0x3c, pack("<3f", 1/80, 1/80, 1/100))
			if i % 7 == 0:
				pair.write(OFFSETS, rng.randbytes(12))
				pair.write(MIRROR+0x320, rng.randbytes(8))
			pair.mock("move_to", approach)
			pair.mock("probe_move", record)
			pair.mock("ascii_command", command)
			if start:
				pair.call("probe_start", script)
			else:
				pair.call("probe_end")
			m = pair.original
			require(m.events.count(("empty",)) == int(not start or script != 0))
			require(m.events[-1][0] == "move" and m.events[-1][4:] == (bits(80), 0))
			if start and i % 7:
				require(m.events[-1][1:4] == (280, -500 & 0xffffffff, 0))
				require(m.cpu.mem_read(OFFSETS, 12) == pack("<3f", 4, -6, 0))


def measure(pair, count, fault, first, last, delta, geometry, correction, stage):
	pair.reset()
	reports.configure(pair, bool(stage & 1))
	pair.write(FLAGS, 3, 1)
	pair.write(CONFIG+4, geometry, 1)
	pair.write(CONFIG+0xbc, int(fault != "disabled"), 1)
	pair.write(DERIVED+0x7e, delta, 1)
	pair.write(MOTION, pack("<2I8iB", 0, 0, 3440, 6880, 3600, -7200, 3600, -7200, 80, 800, correction))
	pair.write(CELLS, pack("<25i", *([10]*25)))
	pair.write(MOTION+0x2c, pack("<7f", 80, 80, 80, 360, 1/80, 1/80, 1/80))
	pair.write(MOTION+0xd8, pack("<3f", 2, 4, 16))
	pair.write(MOTION+0x184, 16000)
	pair.write(TOWER, pack("<3i", 34000, 35000, 34500))
	pair.write(PLANNED, pack("<3i", 160, 320, 1280))
	pair.write(MIRROR+0x320, pack("<11f", 0, 0, 18, 5, -80, -48, 80, -48, 0, 85, 100))
	pair.write(POINTS+16, bytes([int(stage != 0), stage, 0, 0]))

	def sample(m, *_):
		m.events.append(("switch",))
		if fault in ("early", "disabled"):
			m.write(SWITCH, 128)

	def move(m, x, y, z, e):
		if not record(m, x, y, z, e):
			return
		require(x == y == 0)
		m.write(PLANNED+8, (m.read(PLANNED+8)+z) & 0xffffffff)
		for j in range(3):
			m.write(TOWER+4*j, (m.read(TOWER+4*j)+z) & 0xffffffff)
		if m.read(FLAGS, 1) & 64:
			require(z == (-32000 & 0xffffffff) and m.read(REMAINING) == 0xffffffff)
			if fault == "missing":
				return
			left = (1040-m.read(PLANNED+8)) & 0xffffffff
			m.write(REMAINING, left + int(delta == 1))
			m.write(CONTACT, (m.read(TOWER+8)+left) & 0xffffffff)
		elif fault == "stuck" or (fault == "return" and z == 240):
			m.write(SWITCH, 128)

	pair.mock("sample_endstops", sample)
	pair.mock("probe_move", move)
	pair.mock("ascii_command", command)
	pair.mock("wait_motion", lambda m, *_: m.events.append(("wait",)))
	result = pair.call("probe_measure", first, last, count, 1, results=1, limit=1000000)
	m = pair.original
	require(m.events.count(("switch",)) == 2 and m.events.count(("wait",)) == 1)
	if fault in ("early", "missing", "stuck", "return"):
		require(result == ERR and b"Error:" in reports.output(m))
		require(m.read(FLAGS, 1) == (67 if fault == "missing" else 3))
		require(not m.read(POINTS+19, 1))
	else:
		require(b"Z-probe:" in reports.output(m))
		require((b"zCorr:" in reports.output(m)) == bool(correction))
		require(m.read(PLANNED+8) == 1280)
		if count:
			require(result == bits(21.125 if correction else 21), hex(result))
		if stage:
			require(m.read(POINTS+4*(stage-1)) == result)
			require(m.cpu.mem_read(POINTS+17, 3) == bytes([(stage+1)%4, int(stage == 3), 1]))


def verify(pair):
	offsets(pair, Random(0x33f74))
	with pair.intercept("wait_motion", "probe_move", "sample_endstops", "ascii_command", "buffer_write"):
		for i, (count, fault, first, last, delta, geometry, correction) in enumerate(product((1, 2, 3),
				("ok", "early", "missing", "stuck", "return", "disabled"),
				(0, 1), (0, 1), (0, 1), (0, 3), (0, 1))):
			measure(pair, count, fault, first, last, delta, geometry, correction, i % 4)
		for count in (0, 4, 7, 127):
			measure(pair, count, "ok", 1, 1, 1, 3, 0, 3)
