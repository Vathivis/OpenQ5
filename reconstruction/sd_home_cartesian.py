"""Verify Cartesian homing orders, saved coordinates, lift and tool targets."""
from itertools import permutations, product
from random import Random
from struct import pack

from machine import require
from sd_home_axes import (CURRENT, DEST, QUEUES, TURN, UNCHANGED, setup)
from sd_home_delta import (ALL, CALLS, CONFIG, DERIVED, MIRROR, MOTION, PLANNED,
	STATE, arguments, floating, moves, signed, triple)
from sd_home_xyz import NAMES, SIZE, TOOLS
from sd_scan import text

HOME = (*NAMES, "home_delta")
SEEK = tuple(permutations("XYZ"))
BASE = (-10, -20, -30)
FAR = (190, 200, 217.5)
START = (4, -2, 17)
TARGETS = (0xc1200000, 0x80000000, 0x42200000, 0x42200001, 0x43480000, 0x7fc12345)
CURRENTS = (floating(-2), floating(0), floating(-1), floating(38), floating(-0.5), 0x7fc12345)
LAST = MOTION+0xe4


def fixture(pair, order, delta, mode, accept, directions, count=0, flags=0):
	m = setup(pair, flags, mode, accept, ALL, 60, 250, TURN)
	pair.write(CONFIG+4, 3 if delta else 0, 1)
	pair.write(CONFIG+0x74, count & 255, 1)
	pair.write(CONFIG+0x7b, bytes((order & 255, *(d & 255 for d in directions))))
	pair.write(MOTION+0x194, pack("<6f", 200, BASE[0], 220, BASE[1], 250, BASE[2]))
	pair.write(DEST, pack("<3i", 111, 222, 333))
	pair.write(0x20001cd4, floating(1.25))
	pair.write(DERIVED+6, ALL)
	pair.write(DERIVED+0x80, pack("<3f", 2, 2, 2))
	pair.write(DERIVED+0x8c, pack("<3f", 0.5, 0.5, 1.5))
	for i in range(count):
		pair.write(TOOLS+i*SIZE+0x38, pack("<2I", CURRENTS[i], TARGETS[i]))

	def wait(m, *_):
		m.events.append(("wait", triple(m, PLANNED), triple(m, CURRENT)))

	def target(m, value, tool, watch, block):
		m.events.append(("target", value, tool, watch, block))
		m.write(TOOLS+tool*SIZE+0x3c, value)

	pair.mock("wait_motion", wait)
	pair.mock("set_hotend_target", target)
	return m


def fake_axes(pair, alter=False):
	def seek(axis):
		def home(m, *_):
			require(m.read(STATE, 1) & 1)
			m.events.append(("seek", axis, triple(m, PLANNED), triple(m, DEST)))
			i = min(axis, 2)
			m.write(PLANNED+4*i, 600+50*axis)
			m.write(CURRENT+4*i, floating(5+i))
			if alter and i == 2:
				m.write(MOTION+0x198, floating(10))
				m.write(MOTION+0x1a0, floating(20))
		return home

	for i, name in enumerate(HOME):
		pair.mock(name, seek(i))


def queues(m):
	return [e for e in m.events if e[0] in ("delta", "survey")]


def orders(pair):
	for order, axes, delta, mode, accept in product((*range(9), -1, 127), (*product((0, 1), repeat=3),
			(256, 256, 256), (-1, 2, 0)), (False, True), (0, 1, 2), (0, 1)):
		directions = (-1, 1, -1) if accept else (1, -1, 1)
		m = fixture(pair, order, delta, mode, accept, directions)
		fake_axes(pair)
		pair.call("home_cartesian", *axes, limit=900000)
		selected = (axes[0] & 255, axes[1] & 255, axes[2])
		if 1 <= order <= 6:
			sequence = SEEK[order-1]
		elif order in (7, 8):
			sequence = "ZXYZ" if order == 7 else "XYZ"
		else:
			sequence = ""
		expected = [v for v in sequence if selected["XYZ".index(v)]]
		actual = []
		remaining = [111, 222]
		for e in m.events:
			if e[0] == "seek":
				require((e[1] == 3) == delta)
				actual.append("XYZZ"[e[1]])
			elif e[0] == "delta" and e[1] == 1:
				require(delta and e[2:4] == (0, 0))
				axis = next(i for i in range(2) if e[-3][i] == 0 and remaining[i] != 0)
				actual.append("XY"[axis])
				remaining[axis] = 0
		require(actual == expected, order, axes, actual, expected)
		all_queues = queues(m)
		moves_to_real = [e for e in all_queues if not e[1]]
		lifts = (2 if order == 7 else 1) if order in (7, 8) and selected[2] else 0
		require(len(moves_to_real) == 1+lifts)
		for e in moves_to_real:
			require(e[:-3] == (("delta", 0, 1, 1) if mode == 1 else ("survey", 0, 1)))
		require([e[-2] for e in moves_to_real] == [floating(v) for v in ((60, 30) if lifts == 2 else (30,)*lifts)]+[floating(30)])
		require(all(e[-1][2] == floating(20) for e in moves_to_real[:-1]))
		final = [(BASE if d < 0 else FAR)[i] if selected[i] else START[i] for i, d in enumerate(directions)]
		require(moves_to_real[-1][-1] == tuple(signed(floating(v)) for v in final), order, axes, final)
		require(triple(m, CURRENT) == triple(m, LAST) and m.read(DEST+12) == 0xff112233)
		require(text(m).count(b"Warning:") == sum(e[0] == "delta" and not accept for e in all_queues))
		require(b"X:" in text(m) and (m.read(STATE, 1) & 1))


def target_sequences(pair):
	for order, delta, count, z, direction, correction in product((7, 8), (0, 1), (-1, 0, 1, 3, 6),
			(0, 1), (-1, 1), (0, 1)):
		m = fixture(pair, order, delta, delta, 1, (-1, -1, direction), count)
		fake_axes(pair, True)
		if correction:
			pair.write(MOTION+8, pack("<8iB", 400, 800, 400, 0, 400, 0, 1000, 2000, 1))
			pair.write(MIRROR+0x546, pack("<25i", *([37]*25)))
		pair.call("home_cartesian", 1, 1, z, limit=1000000)
		tasks = [e[1:] for e in m.events if e[0] == "target"]
		saved = TARGETS[:max(0, count)] if z else ()
		normal = [v if i else 0 for i, v in enumerate(saved)]
		expected = [(v, i, 0, 0) for i, v in enumerate(normal)]
		expected += [(v, i, 0, 1) for i, v in enumerate(normal) if i in (0, 2, 4)]
		expected += [(v, i, 0, 0) for i, v in enumerate(saved)]
		expected += [(v, i, 0, int(i in (3, 4))) for i, v in enumerate(saved)]
		require(tasks == expected, tasks, expected)
		require(sum(e[0] == "wait" for e in m.events) == z)
		require(m.read(MOTION+0x11c) == (37 if correction and z and direction < 0 else 20))
		require(queues(m)[-1][-1][0] == signed(floating(10 if z else -10)))


def coordinates(pair):
	for mode, order in product((0, 1), (7, 8)):
		m = fixture(pair, order, 0, mode, 1, (-1, -1, -1), 1)
		fake_axes(pair)

		def change(machine, value, tool, watch, block):
			machine.events.append(("target", value, tool, watch, block))
			if value == TARGETS[0]:
				machine.write(MOTION+0x198, floating(11))
				machine.write(MOTION+0x1a0, floating(22))
				machine.write(MOTION+0x1a8, floating(33))

		pair.mock("set_hotend_target", change)
		pair.call("home_cartesian", 1, 1, 1, limit=900000)
		# Order 7 keeps the coordinates saved at each seek. Order 8
		# reads the configuration again after the target calls.
		expect = BASE if order == 7 else (11, 22, 33)
		require(queues(m)[-1][-1] == tuple(signed(floating(v)) for v in expect))

	for mode, mask in product((0, 1), range(8)):
		m = fixture(pair, 0, 0, mode, 1, (-1, -1, -1))
		prior = (4.75, 2, (450 if mode else 430)/80 - 4.25)
		expected = list(BASE)
		for i in range(3):
			if mask & (1 << i):
				pair.write(MOTION+0x198+8*i, floating(UNCHANGED))
				expected[i] = prior[i]
		pair.write(MOTION+0xbc, floating(UNCHANGED))
		pair.call("home_cartesian", 1, 1, 1, limit=900000)
		require(queues(m)[-1][-1] == tuple(signed(floating(v)) for v in expected))
		require(queues(m)[-1][-2] == floating(42))



def linked(pair):
	def select(m, tool, *_):
		m.events.append(("select", tool, triple(m, PLANNED)))

	def probe(m, *args):
		x, y, z, e, feed, wait, check, optimize = arguments(m, *args)
		m.events.append(("move", x, y, z, e, feed, wait, check, optimize, triple(m, PLANNED)))
		for i, steps in enumerate((x, y, z)):
			addr = PLANNED + 4*i
			m.write(addr, (m.read(addr)+steps) & 0xffffffff)

	for order, delta, flags, accept, direction in product(range(1, 9), (0, 1), range(4), (0, 1), (-1, 1)):
		m = fixture(pair, order, delta, delta, accept, (-1, 1, direction), 2, flags)
		pair.mock("select_extruder", select)
		pair.mock("probe_move", probe)
		pair.call("home_cartesian", 1, 1, 1, limit=1600000)
		require(moves(m) and triple(m, CURRENT) == triple(m, LAST))


def generated(pair):
	rng = Random(0x17e88)
	for i in range(160):
		m = fixture(pair, i % 9, i % 2, i % 3, 1, tuple(rng.randrange(256) for _ in range(3)), 2, i%4)
		fake_axes(pair)
		for addr in (CURRENT, MOTION+0x194, MOTION+0x1c0):
			pair.write(addr, rng.randbytes(12))
		pair.write(MOTION+0x1a8, floating(UNCHANGED) if i % 5 == 0 else rng.getrandbits(32))
		pair.write(MOTION+0xbc, floating(UNCHANGED) if i % 3 == 0 else rng.getrandbits(32))
		pair.write(MOTION+0xc4, floating(UNCHANGED))
		pair.write(TOOLS+0x38, rng.randbytes(8))
		pair.call("home_cartesian", i%2, i%3, i%5, limit=1800000)
		require(triple(m, CURRENT) == triple(m, LAST))


def verify(pair):
	with pair.intercept(*CALLS, *QUEUES, "wait_motion", "set_hotend_target"):
		linked(pair)
		with pair.intercept(*HOME):
			orders(pair)
			target_sequences(pair)
			coordinates(pair)
			generated(pair)
