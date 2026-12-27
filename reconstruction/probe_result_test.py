"""Reproduce the three-point adjustment, including singular matrices and raw bit patterns."""
from itertools import product
from random import Random
from struct import pack

from machine import require
from settings import MIRROR
from thermal_targets_test import bits


def calculate(pair, data):
	pair.write(MIRROR+0x330, pack("<6I", *data[:6]))
	pair.write(MIRROR+0x40c, pack("<3I", *data[6:9]))
	return pair.call("probe_result", *data[9:], results=1)


def verify(pair):
	rng = Random(0x34534)
	pair.reset()
	# For these points the plane z = 2*x - y + 3 is exact in binary32.
	for x, y in product((-20, -1, 0, 0.125, 10), (-50, -3, 0, 77)):
		values = (0, 0, 1, 0, 0, 1, 3, 5, 2, x, y)
		require(calculate(pair, list(map(bits, values))) == bits(2*x-y+3))
	normal = list(map(bits, (-80, -48, 80, -48, 0, 85, 0.25, -0.5, 1.25, 16, -24)))
	for word, index in product((0, 1, 0x7fffff, 0x800000, 0x7f7fffff, 0x7f800000,
			0x7fc01234, 0x7fa00003, 0x80000000, 0xff800000, 0xffc05678), range(11)):
		data = normal.copy()
		data[index] = word
		calculate(pair, data)
	for xy in ((0,)*6, (1, 1, 1, 1, 2, 4), (0, 0, 1, 1, 2, 2)):
		calculate(pair, list(map(bits, xy))+normal[6:])
	for _ in range(512):
		calculate(pair, [bits(rng.uniform(-120, 120)) for _ in range(11)])
	for _ in range(1600):
		calculate(pair, [rng.getrandbits(32) for _ in range(11)])
