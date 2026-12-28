"""Check point order, both move destinations and the wait between them."""
from itertools import product
from random import Random
from struct import pack, unpack
from unittest.mock import patch

from display_confirm import ACTIONS
from display_dispatch_test import AXES, FLAGS, MACHINE, NOW, STEPS
from display_level_record_test import CELLS, INITIAL, MIRROR, MOTION, mesh_io
from display_level_step_test import AUTO, WARNING, Z_RATE, motion_io, prepare
from display_print_test import bits
from machine import DATA, FLASH, SRAM, require

XY_RATE = MIRROR+0x348
HEIGHT = MIRROR+0x328
GRID = 0x20003b40
INPUTS = GRID+0x40
POINT = FLAGS+1


def setup(pair, auto, height, lift=0, xy=24, z=2):
	prepare(pair, auto, lift, False, z)
	pair.write(HEIGHT, bits(height))
	pair.write(XY_RATE, bits(xy))
	pair.write(MOTION+0x3c, pack("<2f", 1/32, 1/64))
	pair.write(GRID, pack("<4i", -1, -2, 128, 256))


def visit(pair, grid, point, x=0, y=0, col=0, row=0, wrapper=False):
	run = pair.original.run
	data = pack("<ffii", x, y, col, row)
	pair.write(INPUTS, data)

	def seed(entry, argv, registers, *args):
		if entry in (FLASH+0x19958, FLASH+0x19344):
			registers = list(registers)
			registers[11], registers[4], registers[9], registers[7] = unpack("<4I", data)
			argv = argv[:-1]
		return run(entry, argv, registers, *args)

	with patch.object(pair.original, "run", seed):
		if wrapper:
			pair.call("level_point", point, INPUTS)
		else:
			pair.call("level_visit", grid, point, INPUTS)


def inherited(pair):
	# Non-delta X and Y come from R11 and R4. Above point 24 the grid
	# can also retain R9 and R7. Point 255 can wrap during corner skipping.
	for mode, index in product((0, 1, 3, 7), range(256)):
		setup(pair, index & 1, 1)
		pair.write(MACHINE+4, mode, 1)
		col, row = ((-2, 6), (0, 4), (4, 0), (0, 0))[index % 4]
		visit(pair, MOTION, index-256, 13.25, -5.75, col, row, wrapper=True)
		if index >= 25:
			if mode == 3 and index == 255:
				col, row = 1, 4
			require(pair.original.cpu.mem_read(MOTION, 8) == pack("<ff", col, row))
		if mode != 3:
			require(pair.original.cpu.mem_read(AXES, 8) == pack("<ff", 13.25, -5.75))
	for mode, index, col, row in product((0, 3), (24, 25, 26, 255, 256, 0x80000000, 0xffffffff), (0, 3), (2, 4)):
		setup(pair, 1, 0.125)
		pair.write(MACHINE+4, mode, 1)
		visit(pair, GRID, index, 2.5, 1.75, col, row)
	# A C caller that cannot provide the register state cannot request
	# an inherited move. These refusal checks are outside the stock count.
	m = pair.rewrite
	for mode, point in ((0, 0), (1, 13), (3, 25), (3, 255)):
		pair.write(MACHINE+4, mode, 1)
		before = m.cpu.mem_read(SRAM, DATA)
		m.run(pair.entries["q5_level_point"], (point, 0), [0]*13, 0, 1000, 0)
		require(not m.events and m.cpu.mem_read(SRAM, DATA) == before)


def points(pair, replies):
	for point, grid, auto, ok, height in product(range(25), (MOTION, GRID), (0, 1), (0, 1), (-3, 0, 0.25, 4)):
		setup(pair, auto, height)
		replies["queue"] = ok
		visit(pair, grid, point, 18, -40)
		m = pair.original
		index = point + (point in (0, 4, 20))
		col, row = index % 5, 4-index//5
		require(m.read(grid) == bits(col) and m.read(grid+4) == bits(row))
		scale = 640 if grid == MOTION else 128
		x, y = scale*(col-2), scale*(row-2)
		z = max(0, height)+5
		expected = []
		for value, rate in ((z, 24), (0, 2)):
			location = (bits(x/32), bits(y/64), bits(value))
			steps = (x-16, y+8, int(value*80)-20, 12345)
			if auto:
				expected.append(("queue", 0, 1, 1, location, steps, bits(rate), 0))
				if not ok:
					expected.append(WARNING)
			else:
				expected.append(("survey", 0, 1, location, steps, bits(rate), 0))
			if value:
				expected.append(("wait",))
		require(m.events == expected, m.events, expected)

	for point, mode, xy, z in product(range(25), (0, 1, 3), (6, 999999), (8, 999999)):
		setup(pair, 1, 999994, xy=xy, z=z)
		pair.write(MACHINE+4, mode, 1)
		replies["queue"] = 1
		visit(pair, GRID, point, 999999 if point % 2 else -57.25, 999999 if point % 3 else 32.5)
		require(pair.original.events[0][4][2] == bits(1))

	# A wait can change the second feed, offsets, coordinates and queue path.
	for point in range(25):
		setup(pair, 1, 4)
		replies["changes"] = [(Z_RATE, bits(3)), (0x20001cd4, bits(-1)), (AXES, bits(2.125)), (AUTO, bytes([0]))]
		pair.call("level_point", point, 0)
		require(pair.original.events[-1][0] == "survey" and pair.original.events[-1][5] == bits(3))
	replies.clear()
	replies["queue"] = 1


def queued(pair):
	for point, action, lift in product(range(25), (5008, 5009), (0, 1)):
		setup(pair, 1, 2, lift)
		pair.write(POINT, point, 1)
		pair.write(ACTIONS+40, bytes((19, 0)))
		pair.write(ACTIONS+38, action, 2)
		pair.call("poll_ui_event")
		m = pair.original
		require(m.read(ACTIONS+40, 1) == 0)
		direction = 1 if action == 5008 else -1
		target = point+direction
		if target >= 24:
			target = 0
		if target < 1 and direction < 0:
			target = 24
		if target in (0, 4, 20, 24):
			target += direction
		require(m.read(POINT, 1) == target)
		require(m.read(MOTION) == bits(target % 5) and m.read(MOTION+4) == bits(4-target//5))
		require(m.read(FLAGS+4) == (NOW+30000) & 0xffffffff)
		require([e[0] for e in m.events] == ["queue", "wait"]*lift + ["queue", "wait", "queue"])


def traverse(pair):
	# A complete panel pass skips four corners. Record each step against
	# the physical position produced by the preceding point request.
	with mesh_io(pair):
		for action in (5008, 5009):
			setup(pair, 1, 0)
			pair.write(STEPS, pack("<3f", 80, 80, 80))
			pair.write(MOTION+0x3c, pack("<2f", 1/80, 1/80))
			pair.write(POINT, 0, 1)
			expected = list(INITIAL)
			seen = set()
			for _ in range(21):
				pair.call("ui_action", 0, action, 0)
				index = pair.original.read(POINT, 1)
				cell = index%5 + (4-index//5)*5
				require(cell not in seen and cell not in (0, 4, 20, 24))
				seen.add(cell)
				pair.write(FLAGS+20, bits(0.125))
				pair.call("ui_action", 0, 5012, 0)
				expected[cell] += 10
				require(pair.original.cpu.mem_read(CELLS, 100) == pack("<25i", *expected))


def verify(pair):
	rng = Random(0x19958)
	pair.reset(rng.randbytes(65536))
	with motion_io(pair) as replies:
		points(pair, replies)
		inherited(pair)
		for point, upper in product(range(25), (0, 0x100, -0x100, 0x7fff0000)):
			setup(pair, 0, 1)
			pair.call("level_point", point+upper, 0)
		for _ in range(256):
			setup(pair, rng.randrange(2), rng.uniform(-5, 10))
			pair.write(MOTION+8, rng.randbytes(8))
			pair.write(MOTION+0x3c, pack("<2f", rng.uniform(-0.02, 0.02), rng.uniform(-0.02, 0.02)))
			pair.call("level_point", rng.randrange(25), 0)
		queued(pair)
		traverse(pair)
