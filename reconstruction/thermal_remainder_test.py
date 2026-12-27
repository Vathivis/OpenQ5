"""Check the signed binary32 remainder, exception return and math status."""
from itertools import product
from math import fmod
from random import Random
from struct import pack, unpack

from machine import require
from thermal_scale_test import SINGLE

ERRNO = 0x200028b0
INF = 0x7f800000


def number(word):
	return unpack("<f", pack("<I", word))[0]


def bits(value):
	return unpack("<I", pack("<f", value))[0]


def compare(pair, a, b):
	pair.write(ERRNO, 0xdeadbeef)
	result = pair.call("float_remainder", a, b, results=1)
	if a & 0x7fffffff < INF and 0 < (b & 0x7fffffff) <= INF:
		expect = bits(fmod(number(a), number(b)))
		require(result == expect, hex(a), hex(b), hex(result), hex(expect))
	else:
		require(result == 0x7fffffff)
	domain = (a & 0x7fffffff) < INF and not (b & 0x7fffffff)
	require(pair.original.read(ERRNO) == (33 if domain else 0xdeadbeef))


def verify(pair):
	pair.reset()
	edges = [v | s for s in (0, 0x80000000) for v in SINGLE]
	for a, b in product(edges, repeat=2):
		compare(pair, a, b)
	rng = Random(0x5f828)
	for _ in range(1536):
		compare(pair, rng.getrandbits(32), rng.getrandbits(32))
	for _ in range(512):
		compare(pair, rng.randrange(1, 0x1000000), rng.randrange(1, 0x800000))
	for i in range(1, 255):
		compare(pair, i << 23 | 0x7fffff, 0x5a4d)
		compare(pair, i << 23, 1 << 23 | 1)
