"""Check ARM conversions and every step of the tower angle calculation."""
from itertools import product
from math import nextafter, inf, isfinite, pi
from random import Random
from struct import pack, unpack

from machine import require

ANGLE = 0x20000400
ERROR = 0x200028b0


def words(value):
	return unpack("<2I", pack("<d", value))


def conversions(pair, rng):
	for x in (0, 1, 0x7fffff, 0x800000, 0x1000001, 0x1000003, 0x7f800000,
			0x7f800001, 0x7fc00000, 0x7fffffff, *(rng.getrandbits(31) for _ in range(84))):
		for n in (x, x | 0x80000000):
			for name in ("int_to_float", "uint_to_float"):
				pair.call(name, n, results=1)
			for name in ("int_to_double", "uint_to_double", "float_to_double"):
				pair.call(name, n, results=2)
	for x in (0, 1, 0x7ff0000000000000, 0x7ff0000000000001, 0x7ff8000000000000,
			*(rng.getrandbits(63) for _ in range(110))):
		for n in (x, x | 1 << 63):
			pair.call("double_to_float", n & 0xffffffff, n >> 32, results=1)
	for v in (2.0**-150, 2.0**-126, 2.0**128, 1 + 2.0**-24, 1 + 3*2.0**-24):
		for x in (v, nextafter(v, inf), nextafter(v, -inf)):
			pair.call("double_to_float", *words(x), results=1)


def arithmetic(pair, rng):
	singles = (0, 1, 0x7fffff, 0x800000, 0x3f800000, 0x7f7fffff, 0x7f800000, 0x7fc00000)
	for x, y, a, b in product(singles, singles, (0, 1 << 31), (0, 1 << 31)):
		pair.call("float_multiply", x | a, y | b, results=1)
	for _ in range(400):
		pair.call("float_multiply", rng.getrandbits(32), rng.getrandbits(32), results=1)

	def both(left, right):
		for operation in ("double_add", "double_subtract"):
			pair.call(operation, left & 0xffffffff, left >> 32, right & 0xffffffff, right >> 32, results=2)

	sign = 1 << 63
	infinity = 0x7ff0000000000000
	one = 0x3ff0000000000000
	edges = (0, 1, (1 << 52)-1, 1 << 52, one-1, one, one+1, infinity-1, infinity,
		infinity+3, infinity+0x8000000000034)
	for x, y, a, b in product(edges, edges, (0, sign), (0, sign)):
		both(x | a, y | b)
	for exponent, gap in product((0, 1, 520, 1010, 1989), range(56)):
		for fraction in (0, 1, (1 << 52)-1, rng.getrandbits(52)):
			both(((exponent+gap) << 52) | fraction | (rng.getrandbits(1) << 63),
				(exponent << 52) | rng.getrandbits(52))


def angles(pair, rng):
	def radians(x):
		return x*pi/180

	values = [0.0, -0.0, 2.0**-1074, 2.0**-27, 1.0, -1.0, 1e-120, 1e9, -1e10,
		-1.6406785417686667e-05,  # Stock cosine rounds one bit above ordinary double addition.
		2147483646.5*pi/2, 2147483647*pi/2, 2.0**40, 2.0**54]
	values += [radians(n) for n in range(-360, 361, 5)]
	values += [radians(rng.uniform(-720, 720)) for _ in range(240)]
	for _ in range(180):
		x, = unpack("<d", rng.randbytes(8))
		if isfinite(x):
			values.append(x)
	for x, places in product((*values[:15], 0.125, -1.75, inf, -inf, float("nan")), (-2, 0, 1, 32, 52)):
		pair.write(ANGLE, pack("<d", x))
		pair.call("truncate_double", ANGLE, places & 0xffffffff, results=1)
	for x in values:
		pair.write(ANGLE, pack("<d", x))
		require(pair.call("reduce_angle", ANGLE, results=1) < 4)
	for x in [*values, inf, -inf, float("nan")]:
		for phase in (0, 1, 2, 3):
			pair.write(ERROR, 0)
			pair.call("sine_phase", *words(x), phase, results=2)
			require(pair.original.read(ERROR) == (33 if abs(x) == inf else 0))


def verify(pair):
	rng = Random(0x384ec)
	pair.reset()
	conversions(pair, rng)
	arithmetic(pair, rng)
	angles(pair, rng)
