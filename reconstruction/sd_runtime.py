"""Test full-width patterns, store order, double remainder and the domain flag."""
from itertools import product
from math import fmod
from random import Random

from machine import require
from numeric_arithmetic import FRACTION, INF, SIGN, SPECIAL, UNIT, bits, number, operation

ERROR, DEST = 0x200028b0, 0x20004400


def forward(pair, rng):
	hooks = [(m, m.trace_writes(DEST, 1032)) for m in pair.machines]
	try:
		for offset, size, value in product(range(4), (*range(21), 30, 31, 32, 33, 47, 48, 49, 63, 64,
				65, 66, 67, 68, 127, 128, 129, 511, 512, 1024), (0, 1, 0x80, 255, 256, 0x12345678, 0xffffffff)):
			address = DEST+offset
			pair.write(DEST-1, rng.randbytes(1030))
			require(pair.call("fill_forward", address, value, size, results=1) == address+size)
			pattern = (value*0x01010101) & 0xffffffff
			remaining = size
			expected = []
			while remaining:
				n = 4 if not address & 3 and remaining >= 4 else 1
				expected.append(("write", address, n, pattern if n == 4 else value & 255))
				address += n
				remaining -= n
			require(pair.original.events == expected)
	finally:
		for m, h in hooks:
			m.cpu.hook_del(h)


def remainder(pair, a, b):
	pair.write(ERROR, 0x56781234)
	got = operation(pair, "double_remainder", a, b)
	x, y = a & ~SIGN, b & ~SIGN
	error = not y and x < INF
	require(pair.original.read(ERROR) == (33 if error else 0x56781234), hex(a), hex(b))
	if x >= INF or not y or y >> 32 > INF >> 32:
		expected = 0x7fffffff00000000 | (x & 0xffffffff)
	elif y >= INF:
		expected = a
	else:
		expected = bits(fmod(number(a), number(b)))
	require(got == expected, hex(a), hex(b), hex(got), hex(expected))


def cases(pair, rng):
	for x, y, sx, sy in product(SPECIAL, SPECIAL, (0, SIGN), (0, SIGN)):
		remainder(pair, x | sx, y | sy)
	# Exercise every normalization distance and exact tiny results.
	for bit in range(52):
		for scale in (0, 1, 2):
			y = (1 << bit) + scale
			remainder(pair, y+1, y)
			remainder(pair, (y*3+1) | SIGN, y)
			remainder(pair, (UNIT+y) | SIGN, UNIT)
	for gap in (0, 1, 2, 10, 11, 12, 21, 22, 23, 31, 32, 33, 52, 53, 54, 127, 1023, 2045):
		for low in (0, 1, 0xffffffff, 1 << 32, FRACTION):
			for tail in (0, 1, 0xfffffffe, FRACTION):
				remainder(pair, (gap+1)*UNIT+low, UNIT+tail)
	for i in range(2048):
		a, b = rng.getrandbits(64), rng.getrandbits(64)
		if i % 4 == 0:
			b &= SIGN | FRACTION
		elif i % 4 == 1:
			a &= SIGN | FRACTION
			b &= SIGN | FRACTION
		elif i % 4 == 2:
			b = bits(4)
		remainder(pair, a, b)


def verify(pair):
	pair.reset()
	rng = Random(0x5f630)
	forward(pair, rng)
	cases(pair, rng)
