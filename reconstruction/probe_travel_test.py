"""Exercise tower seek and Z maximum travel with scripted switch observations."""
from itertools import product
from random import Random
from struct import pack, unpack

from unicorn import arm_const as arm

from machine import require
from thermal_targets_test import bits
from kinematics import MOTION, MIRROR, TOWERS, ROD_SQUARED
import reports

REMAINING = MOTION+0x168
CONTACT = MOTION+0x104
TOWER = MOTION+0xd0
MODE = 0x2000a5a4+0x7e
FLAGS = MOTION+0x10c


def arguments(m, x, y, z, e):
	sp = m.cpu.reg_read(arm.UC_ARM_REG_SP)
	feed, wait, check, optimize = unpack("<4I", m.cpu.mem_read(sp, 16))
	require((x, y, e, wait, check, optimize) == (0, 0, 0, 1, 1, 1))
	m.events.append(("travel", z, feed))


def seek(pair, rng):
	def move(m, *args):
		arguments(m, *args)
		require(m.read(FLAGS+2, 1) & 0x40)
		require(m.cpu.mem_read(REMAINING, 12) == b"\xff"*12)
		require(m.cpu.mem_read(MOTION+0x8c, 12) == bytes(12))
		m.write(REMAINING, 931)

	for mode, scale, limit, distance in product((0, 128), (80, 80.125, -3.25),
			(0, 16000, 0xffffffff, 0x7fffffff), (bits(0), bits(200), bits(-150.5), 0x7fc00000, 0x7f800000)):
		pair.reset()
		pair.write(0x20002064, pack("<7i", 1200, *TOWERS))
		pair.write(0x20002050, pack("<3f" if mode else "<3I", *([ROD_SQUARED]*3)))
		pair.write(FLAGS, mode, 1)
		pair.write(FLAGS+2, 0x93, 1)
		pair.write(MOTION+0x1c0, rng.randbytes(12))
		pair.write(MOTION+0x8c, rng.randbytes(12))
		pair.write(MOTION+0x34, bits(scale))
		pair.write(MOTION+0x184, limit)
		pair.write(MIRROR+0x371, distance)
		pair.mock("probe_move", move)
		pair.call("seek_towers", bits(42.5))
		m = pair.original
		require(m.read(FLAGS+2, 1) == 0x93 and m.read(REMAINING) == 931)
		require(m.cpu.mem_read(MOTION+0x1c0, 12) == bytes(12))
		require(len(m.events) == 1 and m.events[0][2] == bits(42.5))
		if limit == 16000 and scale == 80 and distance == bits(200):
			require(m.events == [("travel", 48000, bits(42.5))])


def maximum(pair):
	for mode, buffered, left, change, (low, high) in product((0, 1, 2), (0, 1),
			(-2, -1, 0, 1, 100, 30200), (-100, 0, 60), ((0, 16000), (-500, 14000), (30, 20))):
		def wait(m, *_):
			require(m.read(CONTACT) == (1200 if mode == 1 else 0))
			m.events.append(("wait",))

		def move(m, *args):
			arguments(m, *args)
			if len(m.events) == 2:
				require(m.read(FLAGS, 1) & 0x40 and m.read(REMAINING) == 0xffffffff)
				m.write(REMAINING, left & 0xffffffff)
				m.write(CONTACT, 1200+change)
				m.write(MOTION+0x94, 42000)
			else:
				require(not m.read(FLAGS, 1) & 0x40 and m.read(MOTION+0x94) == 42000-left)

		pair.reset()
		reports.configure(pair, buffered)
		pair.write(MODE, mode, 1)
		pair.write(TOWER, 1200)
		pair.write(FLAGS, 3, 1)
		pair.write(MOTION+0x184, high)
		pair.write(MOTION+0x190, low & 0xffffffff)
		pair.write(MOTION+0x44, bits(0.015625))
		pair.write(MOTION+0xd8, pack("<ff", -3.5, 6.25))
		pair.write(MIRROR+0x32c, bits(4))
		pair.mock("probe_move", move)
		pair.mock("wait_motion", wait)
		result = pair.call("probe_max", results=1)
		m = pair.original
		steps = 2*(high-low)
		travel = steps - (change if mode == 1 else left)
		want = [("wait",), ("travel", steps & 0xffffffff, bits(4))]
		if left >= 0:
			want.append(("travel", (-travel) & 0xffffffff, bits(4)))
			require(result == bits(travel/64) and b"Z-probe max:" in reports.output(m))
			require(m.read(FLAGS, 1) == 3)
		else:
			require(result == bits(-888) and b"z-max homing failed" in reports.output(m))
			require(m.read(FLAGS, 1) == 0x43)
		require([e for e in m.events if e[0] in ("travel", "wait")] == want)


def verify(pair):
	with pair.intercept("wait_motion", "probe_move", "buffer_write"):
		seek(pair, Random(0x16f7c))
		maximum(pair)
