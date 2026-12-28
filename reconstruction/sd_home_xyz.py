"""Compare single-axis homing, including the switch gate and tool corrections."""
from itertools import product
from random import Random
from struct import pack

from machine import require
from sd_home_delta import (CONFIG, DERIVED, ENABLE, HOME, MIRROR, MOTION, PLANNED, TOOL,
	TOWERS, arguments, fixture, floating, moves, observe, triple)

NAMES = ("home_x", "home_y", "home_z")
CALLS = ("wait_motion", "probe_move", "buffer_write", "serial_byte")
G92 = MOTION+0xf0
TOOLS, SIZE = 0x20001324, 0x9c
OFFSETS = ((-15, 20, -35), (5, -12, 14), (3, -9, 7))
FEEDS = (30, 45, 60)
LOW, HIGH = (-100, -200, -300), (400, 500, 600)


def setup(pair, axis, direction, mode=0, count=0, active=0, clearance=0, probe=0, single=0):
	m = fixture(pair, single=single)
	pair.write(ENABLE-3, b"\1"*6)
	pair.write(CONFIG+0x7c+axis, direction & 255, 1)
	pair.write(CONFIG+0xbc, probe, 1)
	pair.write(DERIVED+0x7e, mode, 1)
	pair.write(DERIVED+0x80+4*axis, floating(1.25))
	pair.write(DERIVED+0x8c+4*axis, floating(clearance))
	pair.write(MIRROR+0x328, floating(0.75))
	pair.write(MOTION+0x17c, pack("<6i", *HIGH, *LOW))
	pair.write(G92, pack("<3f", 1, 2, 3))
	pair.write(CONFIG+0x74, count & 255, 1)
	for i, values in enumerate(OFFSETS):
		pair.write(TOOLS+i*SIZE+4, pack("<3i", *values))
	pair.write(TOOL, TOOLS+SIZE*active)
	return m


def services(pair, axis, change=None):
	def wait(m, *_):
		m.events.append(("wait", m.read(HOME, 1), triple(m, PLANNED)))

	def move(m, *args):
		values = arguments(m, *args)
		steps, feed, check = values[axis], values[4], values[6]
		require(all(values[i] == 0 for i in range(4) if i != axis))
		require(values[5] == values[7] == 1)
		m.events.append(("move", steps, feed, check, triple(m, PLANNED), triple(m, TOWERS), m.read(HOME, 1)))
		addr = PLANNED + 4*axis
		m.write(addr, (m.read(addr)+steps) & 0xffffffff)
		if change:
			change(m, len(moves(m)))

	pair.mock("wait_motion", wait)
	pair.mock("probe_move", move)


def switches(pair):
	for axis, direction, low, high in product(range(3), (-128, -1, 0, 1, 2, 127), range(3), range(3)):
		m = setup(pair, axis, direction)
		pair.write(ENABLE-3+axis, low, 1)
		pair.write(ENABLE+axis, high, 1)
		services(pair, axis)
		before = triple(m, PLANNED)
		with observe(pair):
			pair.call(NAMES[axis])
		valid = (direction == -1 and low == 1) or (direction == 1 and high == 1)
		waits = [e for e in m.events if e[0] == "wait"]
		require(waits == ([("wait", 0x93, before)] if axis == 0 else []))
		require(bool(moves(m)) == valid)
		require(m.read(HOME, 1) == (0xd3 if axis == 0 and not valid else 0x93))
		require(m.read(G92+4*axis) == (0 if valid else floating(axis+1)))
		if not valid:
			require(triple(m, PLANNED) == before)


def sequence(pair):
	for axis, d, mode, count, clear, probe in product(range(3), (-1, 1), (0, 1, 2), (-1, 0, 1, 2, 3),
			(-0.25, 0, 1.5), (0, 1, 2)):
		for active in range(max(count, 1)):
			m = setup(pair, axis, d, mode, count, active, clear, probe, active & 1)
			services(pair, axis)
			with observe(pair):
				pair.call(NAMES[axis], limit=800000)
			log = moves(m)
			span = (HIGH[axis]-LOW[axis])*d
			feed = FEEDS[axis]
			expected = [(span*2, feed, 1), (-100*d, feed/3, 0), (200*d, feed/3, 1)]
			position = LOW[axis] if d < 0 else HIGH[axis]
			offset = OFFSETS[active][axis]
			gap = int(max(clear, 0)*80)
			if axis < 2:
				if gap:
					expected.append((-d*gap, feed, int(axis == 0)))
				if count >= 2:
					values = [0]+[v[axis] for v in OFFSETS[:count]]
					limit = max(values) if d < 0 else min(values)
					position += d*limit
					delta = limit-offset
					expected.append((delta, feed, int(axis == 0)))
					require(log[-1][4][axis] == position)
					position += delta
			else:
				adjust = -d*gap
				if d < 0:
					adjust += 200 - (60 if probe == 1 else 0)
				else:
					position -= 200
				expected.append((adjust, feed, 0))
				if count > 0:
					position -= offset
			require([e[1:4] for e in log] == [(steps, floating(speed), check) for steps, speed, check in expected])
			require([e[6] for e in log] == [0xd3]*3 + [0x93]*(len(log)-3))
			require(log[0][4][axis] == -span and triple(m, PLANNED)[axis] == position)
			require(bool(any(triple(m, TOWERS))) == (mode == 1))
			require(m.read(HOME, 1) == 0x93 and not m.read(G92+4*axis))


def extremes(pair, rng):
	for axis, i in product(range(3), range(200)):
		d = 1 if i & 1 else -1
		m = setup(pair, axis, d, count=3, active=i%3, probe=1)
		for addr in (MOTION+0x17c, MOTION+0x188, MOTION+0x2c, MOTION+0xbc, DERIVED+0x80, DERIVED+0x8c):
			pair.write(addr+4*axis, rng.getrandbits(32))
		for j in range(3):
			pair.write(TOOLS+j*SIZE+4+4*axis, rng.getrandbits(32))
		pair.write(MOTION+0x12c, rng.getrandbits(32))
		pair.write(MIRROR+0x328, rng.getrandbits(32))

		def change(m, step):
			if i % 4 == 0:
				m.write(DERIVED+0x80+4*axis, floating(step+0.125))
				m.write(MOTION+0xbc+4*axis, floating(12.5*step))
				m.write(MOTION+0x2c+4*axis, floating(10*step+0.25))
				m.write(TOOL, TOOLS+SIZE*(step%3))
			if i % 5 == 0 and step == 3:
				m.write(ENABLE-3+axis, 0, 1)

		services(pair, axis, change)
		pair.call(NAMES[axis])
		require(len(moves(m)) in (4, 5) and m.read(HOME, 1) == 0x93)


def verify(pair):
	with pair.intercept(*CALLS):
		switches(pair)
		sequence(pair)
		extremes(pair, Random(0x176f4))
