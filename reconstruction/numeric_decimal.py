"""Compare exponent handling, both conversion entries and exact binary64 words."""
from itertools import product
from random import Random

from machine import require
from numeric_arithmetic import INF, SIGN, SPECIAL, bits, words
from numeric_digits import POINT
from numeric_integer import END, ERROR, ERRNO, TEXT
from numeric_locale import FIELDS
from numeric_scale import VALUE

READERS = ("parse_double_checked", "parse_double")


def scaled_products(pair):
	for x, y, sign in product(SPECIAL, SPECIAL, (0, SIGN)):
		pair.write(VALUE, x ^ sign, 8)
		try:
			# AAPCS leaves R1 free before the aligned second argument.
			pair.call("double_scaled_product", VALUE, 0x7f123456, *words(y), results=1)
		except AssertionError as error:
			raise AssertionError("product", hex(x ^ sign), hex(y), error) from error


def scales(pair):
	exponents = (-0x80000000, -999999999, -1024, -768, -513, -512, -511, -325, -324, -323, -308, -307, -257,
		-256, -255, -128, -64, -32, -16, -8, -4, -2, -1, 0, 1, 2, 3, 10, 32, 127, 128, 255, 256, 257, 307,
		308, 309, 511, 512, 513, 768, 1024, 999999999, 0x7fffffff)
	for word, exponent, error in product(SPECIAL, exponents, (0, ERROR)):
		pair.write(ERROR, 0x45450400)
		pair.write(ERRNO, 33)
		pair.call("double_decimal", *words(word | (SIGN if error else 0)), exponent, error, results=2)
		m = pair.original
		require(m.read(ERROR) == 0x45450400 + int(error != 0 and m.read(ERRNO) == 34))


def parse(pair, name, text, power=0, end=END, error=ERROR, point=None, align=0):
	addr = TEXT+align
	pair.write(addr, text+b"\0")
	pair.write(END, 0xdeadbeef)
	pair.write(ERROR, 0x55aa55aa)
	pair.write(ERRNO, 33)
	pair.write(FIELDS, 1 if point else 0)
	if point:
		pair.write(FIELDS+36, POINT)
		pair.write(POINT, point+b"\0")
	args = [addr, end, power]
	if name == "parse_double_checked":
		args.append(error)
	else:
		error = 0
	try:
		lo, hi = pair.call(name, *args, results=2, limit=1200000)
		m = pair.original
		require(m.read(ERRNO) in (33, 34))
		require(m.read(ERROR) == (int(m.read(ERRNO) == 34) if error else 0x55aa55aa))
		if end:
			require(addr <= m.read(END) <= addr+len(text))
		else:
			require(m.read(END) == 0xdeadbeef)
		return (lo | (hi << 32)), m.read(END)-addr if end else None, m.read(ERRNO)
	except AssertionError as failure:
		raise AssertionError(name, text[:100], power, end, error, point, failure) from failure


def examples(pair):
	for name in READERS:
		for text, power, word, used, code in (
				(b"", 0, 0, 0, 33), (b"-?", 0, SIGN, 0, 33), (b"-0", 0, SIGN, 2, 33),
				(b" -NaN(abc)", 7, SIGN-1, 10, 33), (b"+INF!", 0, INF, 4, 33),
				(b"-inFinity", -20, SIGN | INF, 9, 33), (b" -01.25xyz", 0, bits(-1.25), 7, 33),
				(b"1.25e+2", -1, bits(12.5), 7, 33), (b"000.500e+", 0, bits(0.5), 7, 33),
				(b"0x.8p+2;", 0, bits(2), 7, 33), (b"0xFp-1", 1, bits(75), 6, 33),
				(b"1e309", 0, INF, 5, 34), (b"-1e-900", 0, SIGN, 7, 34),
				(b"0x1p1024", 0, INF, 8, 33), (b"0x1p-1074", 0, 1, 9, 33)):
			actual = parse(pair, name, text, power)
			require(actual == (word, used, code), text, actual, (word, used, code))
		require(parse(pair, name, b" +1,25x", point=b",") == (bits(1.25), 6, 33))
		# Prefix recognition accepts the literal dot. The hex digit scanner
		# then expects the selected locale separator and finds no digits.
		require(parse(pair, name, b"-0x.8p2", point=b",") == (SIGN, 0, 33))


def reader_cases(pair):
	cases = (b"", b" ", b" .", b".e", b"--1", b" + 7", b"-invalid", b" +N", b"nan()", b"nan(partial",
		b"-NaN(x 1)", b"NaN(_2)", b"infinite", b"INFinit", b"-iNfIniTy", b"0", b"-0.00e1000000", b"1",
		b"123456789", b"12345678901234567895", b".12345678901234567895", b"0.00000000000000000000000005",
		b"9007199254740993", b"9.99999999999999999e-1", b"4.9406564584124654e-324", b"1.7976931348623157E308",
		b"2.2250738585072014E-308", b"1e+", b"-1E-999999999999", b"1e999999999999", b"0x", b"0x.",
		b"-0x.1", b"0xdeadbeef", b"0x123456789abcdefp1", b"0X1.FFFFFFFFFFFFFP+1023", b"0x1p-1075", b"0x01.p+",
		b"0x1p-1022", b"0x1.fffffffffffffffp-1022", b"1,125", b"0xa,bP+3", b"\xff4")
	for name, word, power, end in product(READERS, cases, (-256, -1, 0, 1, 256), (0, END)):
		parse(pair, name, word, power, end, ERROR if end else 0, b"," if b"," in word else None)
	for name, text, power in product(READERS, (b"1", b"0", b"-1.2e100", b"0x1A.BCp10", b".000001",
			b"7"*512+b"e-410", b"0x"+b"f"*300+b"p-1020"), (-0x80000000, -999999999, -309, 0, 309, 0x7fffffff)):
		parse(pair, name, text, power)


def generated(pair, rng, count):
	for i in range(count):
		base = rng.choice((10, 16))
		length = rng.randrange(1, 50)
		digits = bytes(rng.choices(b"0123456789" if base == 10 else b"0123456789abcdefABCDEF", k=length))
		point = rng.randrange(length+1)
		sign = rng.choice((b"", b"+", b"-", b" \t-", b"\n+"))
		sep = rng.choice((b".", b".", b","))
		prefix = b"" if base == 10 else rng.choice((b"0x", b"0X"))
		exponent = rng.randrange(-390, 390) if base == 10 else rng.randrange(-1150, 1150)
		suffix = (b"e" if base == 10 else b"P")+str(exponent).encode()+b";"
		word = sign+prefix+digits[:point]+sep+digits[point:]+suffix
		parse(pair, READERS[i & 1], word, rng.randrange(-64, 65), END, ERROR, sep, i % 4)


def verify(pair):
	pair.reset(Random(0x24dc8).randbytes(65536))
	scaled_products(pair)
	scales(pair)
	examples(pair)
	reader_cases(pair)
	generated(pair, Random(0x24c80), 800)


def verify_limits(pair):
	generated(pair, Random(0x431b2), 10000)
