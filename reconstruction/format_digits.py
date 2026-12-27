"""Verify fixed, scientific, general and hexadecimal digit placement."""
from itertools import product
from random import Random

from machine import require
from format_output import ALT, BUFFER, FIELD, LEFT, TEXT, ZERO, init, rendered
from numeric_digits import POINT
from numeric_locale import FIELDS


def layout(pair, code, digits, exponent, precision, flags=0, prefix=0, width=0, point=None, count=None):
	if count is None:
		count = len(digits)
	init(pair, prefix=prefix, precision=precision, width=width, flags=flags)
	pair.write(TEXT, digits+b"\0")
	pair.write(FIELDS, int(bool(point)))
	if point:
		pair.write(FIELDS+36, POINT)
		pair.write(POINT, point+b"\0")
	try:
		pair.call("format_digits", FIELD, ord(code), TEXT, count, exponent)
		m = pair.original
		require(m.read(BUFFER+60, 1) == 0x7e and m.read(BUFFER-1, 1) == 0x7e)
		require(m.read(FIELD+12) == BUFFER+prefix)
		require(m.read(FIELD+48) == precision)
		result = rendered(m)
		if flags & ZERO and not flags & LEFT:
			require(len(result)+prefix >= width)
		return result
	except AssertionError as error:
		raise AssertionError(code, digits, exponent, precision, flags, prefix, width, point, count, error) from error


def examples(pair):
	for code, exponent, precision, expected in (
			("f", -4, 6, b"0.000123"), ("f", -2, 1, b"0.0"), ("f", 0, 0, b"1"),
			("F", 1, 4, b"12.3000"), ("F", 4, 2, b"12300.00"), ("f", 8, 0, b"123000000"),
			("g", -4, 6, b"0.000123"), ("G", -5, 6, b"1.23E-05"), ("g", 3, 4, b"1230"),
			("G", 4, 4, b"1.23E+04"), ("e", 0, 3, b"1.230e+00"), ("E", -308, 0, b"1E-308"),
			("a", -1, 3, b"1.230p-1"), ("A", 1023, 0, b"1P+1023")):
		require(layout(pair, code, b"123", exponent, precision) == expected, code, expected)
	require(layout(pair, "g", b"701", 1, 6, ALT, point=b",") == b"70,1000")
	require(layout(pair, "E", b"", 0, 0, ALT) == b"0.E+00")
	require(layout(pair, "e", b"5", 1, 1, ZERO, 1, 9) == b"05.0e+01")


def verify(pair):
	rng = Random(0x44160)
	pair.reset(rng.randbytes(65536))
	examples(pair)
	for code, exponent, precision, flag in product("fFgGeEaA", (-1074, -10, -5, -4, -1, 0, 1, 2, 3, 6, 9, 10, 308, 1024),
			(0, 1, 3, 6, 20, 100), (0, ALT, ZERO, ALT | ZERO, LEFT | ZERO)):
		layout(pair, code, b"159", exponent, precision, flag, 2, 22)
	for code, count, power in product("fgEa", (-1, 0, 1, 2, 7, 18, 30), (-32768, -21, 0, 32767)):
		layout(pair, code, b"3141592653589793238462643383279", power, 8, ALT, count=count)
	for _ in range(500):
		digits = bytes(rng.choices(b"0123456789", k=rng.randrange(1, 32)))
		layout(pair, rng.choice("efgAEFGa"), digits, rng.randrange(-390, 390), rng.randrange(0, 40),
			rng.randrange(32), rng.randrange(4), rng.randrange(60), rng.choice((None, b",", b":")))
