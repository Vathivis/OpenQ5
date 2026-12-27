"""Check both scaled length algorithms, rescaling, payloads and errno."""
from itertools import product
from math import hypot
from random import Random
from struct import pack, unpack

from machine import require
from thermal_remainder_test import ERRNO, bits, number
from thermal_scale_test import SINGLE, MAX, VALUE

DOUBLE = (0, 1, 2, 0xfffffffffffff, 0x10000000000000, 0x10000000000001, 0x1fffffffffffff,
	0x20000000000000, 0x3fe0000000000000, 0x3fefffffffffffff, 0x3ff0000000000000,
	0x3ff0000000000001, 0x3ff8000000000000, 0x4000000000000000, 0x4008000000000000,
	0x4010000000000000, 0x7fefffffffffffff, 0x7ff0000000000000, 0x7ff0000000000001,
	0x7ff0000100000000, 0x7ff8000000000000, 0x7fffffffffffffff)


def split(value):
	return value & MAX, value >> 32


def dbits(value):
	return unpack("<Q", pack("<d", value))[0]


def double(word):
	return unpack("<d", pack("<Q", word))[0]


def compare(pair, kind, a, b):
	wide = kind == "double"
	args = (*split(a), *split(b)) if wide else (a, b)
	size = 2 if wide else 1
	pair.write(ERRNO, 0x12345678)
	pair.write(VALUE, 0xa5a5a5a5)
	pair.call("scaled_hypot_" + kind, *args, VALUE, results=size)
	require(pair.original.read(ERRNO) == 0x12345678)
	require(pair.original.read(VALUE) & 1 == 0)
	value = pair.call("hypot_" + kind, *args, results=size)
	if wide:
		value = value[0] | (value[1] << 32)
	return value


def verify(pair):
	rng = Random(0x58300)
	pair.reset()
	hooks = []
	try:
		for m in pair.machines:
			hooks.append((m, m.trace_writes(VALUE, 4)))
			m.cpu.ctl_flush_tb()
		for kind, values, n in (("single", SINGLE, 32), ("double", DOUBLE, 64)):
			edges = [v | s for s in (0, 1 << (n-1)) for v in values]
			for a, b in product(edges, repeat=2):
				compare(pair, kind, a, b)
			for i in range(512):
				a = rng.getrandbits(n)
				b = rng.getrandbits(n) if i & 1 else a ^ rng.randrange(1024)
				compare(pair, kind, a, b)
			encode, decode = (dbits, double) if n == 64 else (bits, number)
			require(compare(pair, kind, encode(-3), encode(4)) == encode(5))
			top = 0x7fefffffffffffff if n == 64 else 0x7f7fffff
			require(compare(pair, kind, top, top) == top+1)
			require(pair.original.read(ERRNO) == 34)
			for i in range(256):
				a, b = encode(rng.uniform(-1000, 1000)), encode(rng.uniform(-1000, 1000))
				result = compare(pair, kind, a, b)
				expect = encode(hypot(decode(a), decode(b)))
				require(abs(result - expect) <= 2, kind, hex(a), hex(b), hex(result), hex(expect))
	finally:
		for m, hook in hooks:
			m.cpu.hook_del(hook)
			m.cpu.ctl_flush_tb()
