"""Verify group generation, rounding, specials and the mutated field."""
from itertools import product
from random import Random

from machine import require
from format_output import ALT, BUFFER, FIELD, LEFT, ZERO, init, rendered, segment
from numeric_arithmetic import INF, SIGN, SPECIAL, bits
from numeric_digits import POINT
from numeric_locale import FIELDS


def generate(pair, word, code, precision=-1, flags=0, prefix=0, width=0, point=None):
	init(pair, word, prefix, precision, width, flags)
	pair.write(FIELDS, int(bool(point)))
	if point:
		pair.write(FIELDS+36, POINT)
		pair.write(POINT, point+b"\0")
	try:
		pair.call("format_float", FIELD, ord(code), limit=500000)
		m = pair.original
		require(m.read(BUFFER-1, 1) == m.read(BUFFER+60, 1) == 0x7e)
		extra = m.read(FIELD+20)-prefix
		require(extra == (2 if code in "Aa" and (word & ~SIGN) < INF else 0))
		require(m.read(FIELD+12) == BUFFER+prefix+extra)
		return segment(m, BUFFER+prefix, extra)+rendered(m)
	except AssertionError as error:
		raise AssertionError(hex(word), code, precision, flags, prefix, width, point, error) from error


def examples(pair):
	for value, code, precision, expected in (
			(0, "f", -1, b"0.000000"), (0.25, "f", 1, b"0.3"), (1.25, "f", 1, b"1.3"),
			(-1.25, "f", 2, b"1.25"), (9.5, "f", 0, b"10"), (0.125, "e", 2, b"1.25e-01"),
			(3.0, "E", 0, b"3E+00"), (1, "g", 0, b"1"), (1, "a", -1, b"0x8p-3"),
			(0.5, "A", -1, b"0X8P-4"), (0, "a", -1, b"0x0p+0"), (1.5, "a", 3, b"0xc.000p-3")):
		got = generate(pair, bits(value), code, precision)
		require(got == expected, value, code, got, expected)
	require(generate(pair, INF, "e") == b"inf")
	require(generate(pair, INF+1, "A") == b"NAN")
	require(generate(pair, bits(5.5), "F", 3, ZERO, 1, 9, b",") == b"0005,500")


def sample(pair, rng, count):
	for _ in range(count):
		generate(pair, rng.getrandbits(64), rng.choice("aAeEfFgG"), rng.randrange(-2, 45),
			rng.randrange(32), rng.randrange(3), rng.randrange(120), rng.choice((None, b",", b".")))


def verify(pair):
	rng = Random(0x43d74)
	pair.reset(rng.randbytes(65536))
	examples(pair)
	values = (*SPECIAL, *(bits(value) for value in (0.000099999, 0.0001, 0.49, 0.5, 0.99999999999, 1.25, 1.5,
		9.9999, 99.999, 10000000, 12345678, 123456789012345, 3.141592653589793, 1e-300, 1e300)))
	for word, code, precision in product(values, "aAeEfFgG", (-1, 0, 1, 3, 6, 12, 16, 20, 40)):
		flags = rng.choice((0, ALT, ZERO, ALT | ZERO, ZERO | LEFT))
		generate(pair, word | (SIGN if precision & 1 else 0), code, precision, flags, 1, 22)
	for precision, word in product((0, 1, 6, 12), (bits(1.9999999999999998), bits(0.9999999999999999), INF-1)):
		generate(pair, word, "a", precision, ALT)
		generate(pair, word, "f", precision, ZERO)
	sample(pair, rng, 600)


def verify_limits(pair):
	sample(pair, Random(0x44160), 10000)
