"""Check the panel QR encoder against ARM with synthetic inputs and generated coefficients."""
from random import Random

from display_qr_data_test import BITS, SOURCE
from display_qr_grid_test import GRID, COUNT, SIZE, WORDS, LEVEL
from machine import require

VERSION, MASK = LEVEL+4, LEVEL+8


def double(x):
	return (x << 1) ^ (0x11d if x & 128 else 0)


def multiply(a, b):
	value = 0
	while b:
		if b & 1:
			value ^= a
		a = double(a)
		b >>= 1
	return value


def install(pair):
	# Derive the generator for each selected parity length. The two
	# machines see the same coefficients and the same synthetic patterns.
	log = {}
	root = 1
	for power in range(255):
		log[root] = power
		root = double(root)
	generator = [1]
	for length in range(1, 31):
		generator.append(0)
		for index in range(length, 0, -1):
			generator[index] ^= multiply(root, generator[index-1])
		root = double(root)
		if length >= 7:
			table = 0x20003000+32*length
			pair.write(GRID+0x1bc+4*length, table)
			pair.write(table, bytes(log[x] for x in generator[1:]))
	for size, offset in ((7, 0x60c), (5, 0x614)):
		rows = []
		for row in range(size):
			values = [min(x, row, size-1-row, size-1-x) != 1 for x in range(size)]
			rows.append(sum(value << i for i, value in enumerate(values)))
		pair.write(GRID+offset, bytes(rows))


def check_parity(words, count):
	root = 1
	for _ in range(count):
		value = 0
		for byte in words:
			value = multiply(value, root) ^ byte
		require(value == 0)
		root = double(root)


def encode(pair, text):
	pair.write(SOURCE, text+b"\0")
	return pair.call("qr_encode", SOURCE, results=1, limit=4000000)


def symbols(pair, rng):
	pair.write(LEVEL, bytes([255])*12)
	require(encode(pair, b"") == 0)
	require(pair.original.read(LEVEL) == pair.original.read(MASK) == 0)
	require(pair.original.read(VERSION) == 0xffffffff)
	for text in (b"Q", b"Q5", b"00123456789", b"ABCD1234567", b"test.example", b"\x81@\xe0\xa1",
			b"7"*41, b"X"*25, b"a"*17, b"\x81@"*10, b"\xeb\xbf"*10, b"0"*20+b"q"):
		require(encode(pair, text) == 1)
		require(pair.original.read(VERSION) == 1)
		require(pair.original.read(SIZE) == 21 and pair.original.read(COUNT) == 26)
		require(pair.original.read(MASK) == 0)
		require(set(pair.original.cpu.mem_read(GRID, 441)) == {0, 1})
		check_parity(pair.original.cpu.mem_read(WORDS, 26), 7)
	for i in range(150):
		payload = bytes(rng.randrange(1, 256) for _ in range(i % 17+1))
		pair.write(GRID+0x60c, rng.randbytes(13))
		require(encode(pair, payload) == 1)
		require(pair.original.read(SIZE) == 21)
		check_parity(pair.original.cpu.mem_read(WORDS, 26), 7)
	install(pair)
	for n in (174, 193, 214):
		require(encode(pair, b"x"*234+b"1"*25+b"z"*n) == 0)
		require(pair.original.read(BITS) == 0xffffffff)


def scores(pair, rng):
	# Normal calls select mask zero. Exercise the optional scoring branch
	# by changing the requested mask when placement supplies synthetic bits.
	def place(m, *_):
		m.write(MASK, requested)
		m.write(GRID, grid)

	with pair.intercept("qr_place"):
		pair.mock("qr_place", place)
		for requested in (*range(8), *([0xffffffff]*8)):
			grid = bytes(rng.choice((0, 2, 0x20, 0x30)) for _ in range(441))
			require(encode(pair, b"Q5") == 1)
			selected = pair.original.read(MASK)
			require(selected == requested if requested < 8 else selected < 8)


def larger_blocks(pair):
	# Compare the codewords and the call interface before grid placement.
	# The stock panel keeps its 21-byte stride when the selected size grows.
	def record(m, *_):
		n = m.read(COUNT)
		m.events.append((m.read(VERSION), m.read(SIZE), bytes(m.cpu.mem_read(WORDS, n))))
		m.write(SIZE, 0)

	with pair.intercept("qr_patterns", "qr_place", "qr_mask", "qr_format"):
		pair.mock("qr_patterns", record)
		for name in ("qr_place", "qr_mask", "qr_format"):
			pair.mock(name, lambda *_: 0)
		for length in (18, 19, 32, 33, 53, 54, 78, 79, 106, 107, 134, 135, 154, 155, 192, 193,
				230, 231, 254, 255):
			require(encode(pair, b"q"*length) == 1)
			version, side, words = pair.original.events[0]
			require(2 <= version <= 10 and side == 17+4*version)
			if version < 6:
				check_parity(words, (10, 15, 20, 26)[version-2])
		for n in (75, 120, 157):
			require(encode(pair, b"x"*210+b"8"*n) == 1)
			require(pair.original.events[0][0] in (10, 11))


def verify(pair):
	rng = Random(0x59d14)
	pair.reset(rng.randbytes(65536))
	install(pair)
	symbols(pair, rng)
	scores(pair, rng)
	larger_blocks(pair)
