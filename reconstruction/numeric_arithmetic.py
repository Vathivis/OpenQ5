"""Check both halves of each software double result, including NaN payloads."""
from itertools import product
from random import Random
from struct import pack, unpack

from machine import require

SIGN, UNIT, INF = 1 << 63, 1 << 52, 0x7ff << 52
MASK = (1 << 64)-1
FRACTION = UNIT-1
SPECIAL = (0, 1, 2, 3, 0x7fffffff, 0x80000000, 0xffffffff, 1 << 32, 1 << 51, UNIT-1, UNIT, UNIT+1, 2*UNIT-1,
	(1022 << 52), (1023 << 52), (1023 << 52)+1, (1023 << 52)+(UNIT >> 1), 1024 << 52, INF-1, INF,
	INF+1, INF+0xffffffff, INF+(1 << 32), INF+(1 << 51), INF+0x8000012345678, INF+FRACTION)


def words(word):
	return word & 0xffffffff, word >> 32


def bits(value):
	return int.from_bytes(pack("<d", value), "little")


def number(word):
	return unpack("<d", word.to_bytes(8, "little"))[0]


def operation(pair, name, x, y):
	try:
		lo, hi = pair.call(name, *words(x), *words(y), results=2)
	except AssertionError as error:
		raise AssertionError(name, hex(x), hex(y), error) from error
	return lo | (hi << 32)


def boundaries(pair, name):
	for x, y in product(SPECIAL, repeat=2):
		for sx, sy in ((0, 0), (SIGN, SIGN), (0, SIGN), (SIGN, 0)):
			operation(pair, name, x | sx, y | sy)
	for shift, fraction in product((1, 2, 19, 20, 21, 22, 30, 31, 32, 33, 40, 50, 51, 52, 53, 54),
			(0, 1, 2, 0x7fffffff, 0x80000000, 0xffffffff, 1 << 32, 1 << 50, 1 << 51, UNIT-1)):
		x = UNIT | fraction
		scale = 1023 + (shift if name == "double_divide" else -shift)
		operation(pair, name, x, scale << 52)
		operation(pair, name, x | SIGN, (scale << 52)+1)


def sample(pair, rng, count):
	for i in range(count):
		x, y = rng.getrandbits(64), rng.getrandbits(64)
		if i % 4 == 0:
			x &= SIGN | FRACTION
		elif i % 4 == 1:
			y &= SIGN | FRACTION
		elif i % 4 == 2:
			x = (x & (SIGN | FRACTION)) | UNIT
			y = (y & (SIGN | FRACTION)) | (rng.randrange(960, 1085) << 52)
		operation(pair, "double_multiply", x, y)
		operation(pair, "double_divide", x, y)


def verify(pair):
	pair.reset()
	for name in ("double_multiply", "double_divide"):
		boundaries(pair, name)
	sample(pair, Random(0x223cc), 1600)
	require(operation(pair, "double_multiply", bits(0.25), bits(-4.0)) == bits(-1.0))
	require(operation(pair, "double_divide", bits(10.0), bits(4.0)) == bits(2.5))


def verify_limits(pair):
	sample(pair, Random(0x318ec), 50000)
