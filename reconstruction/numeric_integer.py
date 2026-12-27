"""Test integer conversion, scanner position and both range indicators."""
from itertools import product
from random import Random

from machine import require

TEXT, END, ERROR, ERRNO = 0x20004200, 0x20005210, 0x20005218, 0x200028b0
BLANK = b" \t\r\n\v\f"
DIGITS = b"0123456789abcdefghijklmnopqrstuvwxyz"
CHECKED, UNSIGNED, SIGNED = "parse_uint_checked", "parse_uint", "parse_int"


def encode(value, base):
	text = bytearray()
	while value:
		value, digit = divmod(value, base)
		text.append(DIGITS[digit])
	return bytes(reversed(text)) or b"0"


def reference(text, base, signed):
	"""Use Python's unbounded integer for the magnitude, with the observed sign rules."""
	i = 0
	negative = []
	for _ in range(1+signed):
		while i < len(text) and text[i] in BLANK:
			i += 1
		negative.append(text[i:i+1] == b"-")
		if text[i:i+1] in (b"-", b"+"):
			i += 1
	if base in (0, 16) and text[i:i+2].lower() == b"0x":
		i += 2
		base = 16
	if base == 0:
		base = 8 if text[i:i+1] == b"0" else 10
	if not 2 <= base <= 36:
		return 0, 0, False
	first = i
	while i < len(text) and text[i:i+1].lower() in DIGITS[:base]:
		i += 1
	if i == first:
		return 0, 0, False
	value = int(text[first:i], base)
	overflow = value > 0xffffffff
	if overflow:
		value = 0xffffffff
	elif negative[-1]:
		value = (-value) & 0xffffffff
	if signed:
		limit = 0x80000000 if negative[0] else 0x7fffffff
		overflow |= value > limit
		value = min(value, limit)
		if negative[0]:
			value = (-value) & 0xffffffff
	return value, i, overflow


def test(pair, name, text, base, end=END, error=ERROR, align=0):
	addr = TEXT+align
	pair.write(addr, text+b"\0")
	pair.write(END, 0xaaaa5555)
	pair.write(ERROR, 0x12345678)
	pair.write(ERRNO, 33)
	args = [addr, end, base]
	if name == UNSIGNED:
		error = 0
	else:
		args.append(error)
	try:
		result = pair.call(name, *args, results=1, limit=1200000)
		value, consumed, overflow = reference(text, base, name == SIGNED)
		m = pair.original
		require(result == value, result, value)
		require(m.read(END) == (addr+consumed if end else 0xaaaa5555))
		require(m.read(ERROR) == (overflow if error else 0x12345678))
		require(m.read(ERRNO) == (34 if overflow else 33))
	except AssertionError as error:
		raise AssertionError(name, text[:80], base, error) from error


def verify(pair):
	rng = Random(0x24ae8)
	pair.reset(rng.randbytes(65536))
	names = (CHECKED, UNSIGNED, SIGNED)
	for base, value, negative in product(range(2, 37), (0, 1, 15, 99, 0x7ffffffe, 0x7fffffff,
			0x80000000, 0x80000001, 0xfffffffe, 0xffffffff, 0x100000000, 0x100000001, 2**70+9), (0, 1)):
		word = encode(value, base)
		if (base+value+negative) & 1:
			word = word.upper()
		text = (b"\t-" if negative else b" +")+b"0"*(value%7)+word+b"!tail"
		for name in names:
			test(pair, name, text, base, align=value%4)
	for text, base in product((b"", b" ", BLANK, b"\t+", b"-", b"0", b"0x", b"+0X", b"-0xg", b"0XABCD!",
			b"+123abc", b"--1", b"- -1", b"--0", b" + -0xFF", b"+++3", b"0777", b"0999", b"bAdF00D.",
			b"7_3", b"0b101", b"123.456", b"*\xff", b"\x8023", b"  -000001e-3", b"-42949672960z"),
			(-0x80000000, -1, 0, 1, 2, 7, 8, 10, 16, 33, 36, 37, 0x7fffffff)):
		for name in names:
			test(pair, name, text, base)
	for name, end, error, text in product(names, (0, END), (0, ERROR),
			(b"-1", b"0x", b"x", b"000", b"2147483648", b"-2147483649", b"+4294967296", b"-0xFFFFFFFF")):
		test(pair, name, text, 0, end, error)
	for name in names:
		for text in (b"0"*1000+b"18", b"9"*512+b"_", b"0x"+b"f"*256, b"\t"*512+b"42"):
			test(pair, name, text, 16 if text.startswith(b"0x") else 10)
		for _ in range(240):
			base = rng.choice((0, *range(2, 37)))
			word = encode(rng.getrandbits(rng.randrange(1, 80)), base or 10)
			prefix = rng.choice((b"", b"\r+", b"\v-", b"\f++", b"--", b"+ -", b"-\t+"))
			test(pair, name, prefix+word+rng.choice((b"#", b"q", b"\xff", b"e+2")), base, align=rng.randrange(4))
