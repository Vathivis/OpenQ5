"""Check G2/G3 dispatch with synthetic command records and the shared travel code."""
from itertools import product
from random import Random
from struct import pack

from machine import require
import reports
import thermal_arc_segment_test as arc
from thermal_remainder_test import ERRNO, bits, number
from unicorn import arm_const as arm

COMMAND = 0x20003800
INCHES = arc.MOTION+0x108


def command(pair, g, fields, extra, x, y, z, e, f, i, j, r):
	pair.write(COMMAND, bytes(92))
	pair.write(COMMAND, pack("<HH", fields | 4, extra))
	pair.write(COMMAND+8, g, 2)
	pair.write(COMMAND+12, pack("<5f", x, y, z, e, f))
	pair.write(COMMAND+40, pack("<3f", i, j, r))


def isolated(pair):
	def segments(m, start, end, center, radius):
		def words(address, count):
			return tuple(m.read(address+4*j) for j in range(count))
		clockwise = m.read(m.cpu.reg_read(arm.UC_ARM_REG_SP))
		m.events.append(("segments", words(start, 3), words(end, 4), words(center, 2), radius, clockwise))

	def linear(m, address, *_):
		require(address == COMMAND)
		m.events.append(("prepare",))
		m.write(arc.CURRENT, bytes(m.cpu.mem_read(COMMAND+12, 12)))
		m.write(arc.DEST+12, 125)
		return m.read(COMMAND+4, 2)

	pair.reset()
	pair.mock("linear_move", linear)
	pair.mock("arc_segments", segments)
	for k, (g, inch, extra, r) in enumerate(product((2, 3, 5), (0, 1, 2), range(8),
			(0, 1, 2.5, 5, -5, 1e30, float("inf"), float("nan")))):
		reports.configure(pair, bool(k & 1))
		pair.write(INCHES, inch, 1)
		pair.write(arc.CURRENT, pack("<3f", 0, 0, 10))
		pair.write(arc.MOTION+0x48, bits(0.125))
		command(pair, g, 0x78, extra, 3, 4, 15, 22, 600, 3, -4, r)
		pair.write(COMMAND+4, 1, 2)
		pair.write(ERRNO, 0x12345678)
		pair.call("arc_move", COMMAND)
		m = pair.original
		calls = [event for event in m.events if event[0] == "segments"]
		require(m.events[0] == ("prepare",))
		if calls:
			require(len(calls) == 1)
			_, start, target, center, radius, clockwise = calls[0]
			require(start == (0, 0, bits(10)) and target == (bits(3), bits(4), bits(15), bits(15.625)))
			require(clockwise == (g == 2))
			if not extra & 4:
				require(center == (bits(76.2 if inch else 3) if extra & 1 else 0,
					bits(-101.6 if inch else -4) if extra & 2 else 0))
				if extra == 3:
					require(number(radius) == (127 if inch else 5))
		else:
			require(extra & 4 and b"Invalid arc" in reports.output(m))
			if not inch and r in (0, 1):
				require(m.read(ERRNO) == 33)
	# A rejected move returns immediately. A zero chord with positive R
	# reaches the segment builder with invalid center components.
	for ok, r in ((0, 5), (1, 0), (1, 5)):
		pair.write(arc.CURRENT, pack("<3f", 0, 0, 10))
		command(pair, 2, 24, 4, 0, 0, 10, 0, 0, 0, 0, r)
		pair.write(COMMAND+4, ok, 2)
		pair.call("arc_move", COMMAND)
		if not ok:
			require(pair.original.events == [("prepare",)])
		elif not r:
			require(b"Invalid arc" in reports.output(pair.original))
		else:
			require(pair.original.events[-1][0] == "segments")

	rng = Random(0x110ee)
	for k in range(256):
		pair.write(INCHES, k & 1, 1)
		pair.write(arc.CURRENT, pack("<3f", *(rng.uniform(-50, 50) for _ in range(3))))
		command(pair, 2+k%2, 0x78, k%8, *(rng.uniform(-100, 100) for _ in range(8)))
		pair.write(COMMAND+4, 1, 2)
		pair.call("arc_move", COMMAND)


def setup(pair, delta=1, rotate=0, cold=0, accepted=1):
	pair.reset()
	reports.configure(pair, True)
	arc.geometry(pair, (4, 0, 10), (0, 4, 10, 15), (-4, 0), 40)
	arc.backend(pair, delta, accepted, rotate, cold)
	pair.write(arc.CURRENT, pack("<3f", 4, 0, 10))
	pair.write(arc.MOTION+0xe4, pack("<3f", 4, 0, 10))
	pair.write(arc.MOTION+0x3c, pack("<4f", 1/80, 1/80, 1/400, 0.01))
	pair.write(arc.PLANNED, pack("<4i", 320, 0, 4000, 1200))
	pair.write(arc.MOTION+0x128, bits(1))
	pair.write(arc.MOTION+0x144, bits(10000))
	pair.write(arc.MOTION+0x1a4, bits(200))
	pair.write(arc.MOTION+0x1b0, 100)
	pair.write(arc.CONFIG+4, 3, 1)
	pair.write(arc.CONFIG+0x74, 1, 1)


def integration(pair):
	for g, extra, relative, delta, rotate, cold in product((2, 3), (1, 3, 4, 7), (0, 1), (0, 1), (0, 1), (0, 1)):
		setup(pair, delta, rotate, cold)
		pair.write(INCHES+2, relative, 1)
		command(pair, g, 0x158, extra, -4 if relative else 0, 4, 0, 3 if relative else 15, 2400,
			-4, 0, -4 if extra == 7 else 4)
		pair.call("arc_move", COMMAND, limit=5000000)
		m = pair.original
		records = [e for e in m.events if e[0] == "queue"]
		require(records)
		require(records[-1][1:4] == ((320, 0, 4000) if rotate else (0, 320, 4000)))
		require(records[-1][4] == (1200 if cold and relative else 1500))
		require(m.read(arc.CURRENT) == 0 and m.read(arc.CURRENT+4) == bits(4))
		if extra in (1, 3):
			require(len(records) == (18 if g == 2 else 6))
	for g, fields, extra, x, radius in ((2, 0, 1, 0, 4), (3, 24, 4, 0, 1), (2, 24, 1, 200, 1)):
		setup(pair)
		command(pair, g, fields, extra, x, 4, 10, 0, 0, -4, 0, radius)
		pair.call("arc_move", COMMAND, limit=5000000)
		require(not any(e[0] == "queue" for e in pair.original.events))
		if extra == 4:
			require(b"Invalid arc" in reports.output(pair.original))


def verify(pair):
	with pair.intercept("linear_move", "arc_segments", "buffer_write"):
		isolated(pair)
	with pair.intercept(*arc.BACKEND):
		integration(pair)
