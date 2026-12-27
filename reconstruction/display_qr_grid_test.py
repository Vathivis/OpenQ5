"""Check both copy directions, reserved modules, all masks and scoring patterns."""
from itertools import product
from random import Random

from machine import require

GRID = 0x20000d08
SIZE, COUNT, WORDS, LEVEL = GRID+0x2d0, GRID+0x46c, GRID+0x470, GRID+0x600


def moves(pair, rng):
	base = 0x20004000
	for start, offset, length in product(range(4), (-25, -9, -4, -1, 0, 1, 2, 3, 4, 7, 16, 25, 45),
			(0, 1, 2, 3, 4, 7, 8, 9, 15, 16, 17, 26, 31, 32, 63, 180)):
		source = 32+start
		dest = source+offset
		buf = bytearray(rng.randbytes(272))
		pair.write(base, bytes(buf))
		buf[dest:dest+length] = buf[source:source+length]
		pair.call("move_bytes", base+dest, base+source, length)
		require(pair.original.cpu.mem_read(base, len(buf)) == buf)


def template():
	for x, y in product(range(21), repeat=2):
		fixed = x == 6 or y == 6 or x < 9 and (y < 9 or y >= 13) or x >= 13 and y < 9
		yield (0x30 if (x+y) % 2 else 0x20) if fixed else 0


def patterns(pair, rng):
	for version in range(1, 41):
		# Exercise version information with pre-reserved centers outside the
		# panel's normal 21-column grid. Do not feed these probes to placement.
		pair.write(GRID, bytes([0x20])*4096)
		pair.write(GRID+0x60c, rng.randbytes(13))
		pair.write(SIZE, 32)
		pair.write(LEVEL+4, version)
		pair.call("qr_patterns")
	for version in (1, 2, 3, 4, 5, 7):
		for repeat in range(16):
			pair.write(GRID, rng.randbytes(1024) if repeat else bytes(1024))
			pair.write(GRID+0x60c, rng.randbytes(13))
			pair.write(SIZE, min(29, 17+4*version))
			pair.write(LEVEL+4, version)
			pair.call("qr_patterns")
			if version == 1 and not repeat:
				cells = bytes(pair.original.cpu.mem_read(GRID, 441))
				require([v & 32 for v in cells] == [v & 32 for v in template()])


def placement(pair, rng):
	grid = bytes(template())
	require(grid.count(0) == 208)
	pair.write(SIZE, 21)
	for count in range(27):
		payload = rng.randbytes(26)
		pair.write(GRID, grid)
		pair.write(COUNT, count)
		pair.write(WORDS, payload)
		pair.call("qr_place")
		placed = bytes(pair.original.cpu.mem_read(GRID, 441))
		require(placed.count(2) == sum(v.bit_count() for v in payload[:count]))
		require(all(a == b for a, b in zip(grid, placed) if a & 32))
		if count:
			require(placed[-1] == (payload[0] >> 7)*2)
		for mask in (*range(8), 15, 0xffffffff):
			pair.call("qr_mask", mask)
			cells = bytes(pair.original.cpu.mem_read(GRID, 441))
			require(all(a == b if a & 32 else a == b & 0xfe for a, b in zip(placed, cells)))


def format_bits(pair, rng):
	for size, level, mask in product((21, 25, 29), (0, 1, 2, 3, 7), range(8)):
		pair.write(GRID, rng.randbytes(21*size+size))
		pair.write(SIZE, size)
		pair.write(LEVEL, level)
		pair.call("qr_format", mask)
		require(pair.original.read(GRID+8*21+size-8, 1) == 0x30)
		if size == 21 and level == mask == 0:
			row = [pair.original.read(GRID+21*(20-i)+8, 1) for i in range(8)]
			require(sum((v >> 4 & 1) << i for i, v in enumerate(row)) == 0xc4)


def penalties(pair, rng):
	for size in range(22):
		pair.write(SIZE, size)
		for value in (0, 1, 2, 0x20, 0x30):
			pair.write(GRID, bytes([value])*441)
			score = pair.call("qr_penalty", results=1, limit=400000)
			lines = 2*size*(size-2) if size >= 5 else 0
			require(score == lines+3*max(size-1, 0)**2+100)
		for mask in range(8):
			pair.write(GRID, rng.randbytes(441))
			pair.call("qr_mask", mask)
			pair.call("qr_penalty", results=1, limit=400000)
	for start, axis, left, right in product(range(15), (1, 21), (0, 1, 2, 4), (0, 1, 2, 4)):
		cells = bytearray(441)
		for k in (0, 2, 3, 4, 6):
			cells[(start+k)*axis] = 0x30 if k & 1 else 1
		if left and start >= left:
			cells[(start-left)*axis] = 1
		if right and start+6+right < 21:
			cells[(start+6+right)*axis] = 1
		pair.write(GRID, bytes(cells))
		pair.call("qr_penalty", results=1, limit=400000)


def verify(pair):
	rng = Random(0x5d824)
	pair.reset(rng.randbytes(65536))
	moves(pair, rng)
	patterns(pair, rng)
	placement(pair, rng)
	format_bits(pair, rng)
	penalties(pair, rng)
