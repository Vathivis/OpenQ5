"""Exercise the formatter through its raw argument cursor and public variadic ABI."""
from itertools import product
from random import Random

from machine import require
from format_output import CURSOR, DEST, FIELD, TEXT, WRITER, segment, writer_pointer
from numeric_arithmetic import INF, MASK, SIGN, bits, words
from numeric_locale import FIELDS

ARGUMENTS, SOURCE, COUNT = 0x20005800, 0x20005600, 0x20005700
FORMATS = ("format_fields", "format")


def pack_args(values, offset=0):
	data = []
	for arg in values:
		if isinstance(arg, tuple):
			if ((offset//4)+len(data)) & 1:
				data.append(0x43f0cc17)
			data.extend(arg)
		else:
			data.append(arg & 0xffffffff)
	return data


def prepare(pair, fmt):
	pair.write(TEXT, fmt+b"\0"*8)
	pair.write(CURSOR, DEST)
	pair.write(DEST-1, b"\x7e"*1602)
	pair.write(COUNT, b"\x7e"*64)
	pair.write(SOURCE, b"Q5 print\0test"+b"\0"*32)
	pair.write(FIELDS, 0)


def execute(pair, name, fmt, *values, offset=0, expected=None):
	prepare(pair, fmt)
	args = pack_args(values, offset)
	try:
		if name == "format":
			require(offset == 0)
			result = pair.call("format", DEST, TEXT, *args, results=1, limit=1500000)
		else:
			address = ARGUMENTS+offset
			pair.write(FIELD, address)
			if args:
				pair.write(address, b"".join(v.to_bytes(4, "little") for v in args))
			result = pair.call("format_fields", WRITER, CURSOR, TEXT, FIELD, results=1, limit=1500000)
			require(pair.original.read(FIELD) == address+4*len(args), "argument cursor")
			require(pair.original.read(CURSOR) == DEST+result)
		m = pair.original
		require(result < 1600 and m.read(DEST-1, 1) == 0x7e)
		output = segment(m, DEST, result)
		require(m.read(DEST+result, 1) == (0 if name == "format" else 0x7e))
		require(m.read(DEST+result+1, 1) == 0x7e)
		if expected is not None:
			require(output == expected, output, expected)
		return output
	except AssertionError as error:
		raise AssertionError(name, fmt, values, offset, error) from error


def examples(pair, name):
	for fmt, args, expected in (
			(b"", (), b""), (b"abc", (), b"abc"), (b"[%%]", (), b"[%]"), (b"%c%c", (0, 0x1234), b"\x004"),
			(b"%-6.3s", (SOURCE,), b"Q5    "), (b"%+05d/%#04X", (-32, 10), b"-0032/0X0A"),
			(b"%.0u %#.0o", (0, 0), b" 0"), (b"%p %08p", (0, 0xabc), b"0 00000abc"),
			(b"%zd %td", (-1, -1), b"4294967295 -1"), (b"%hhu %hd", (-1, 0xfffe), b"255 -2"),
			(b"%lld %ju", (words(SIGN), words(MASK)), b"-9223372036854775808 18446744073709551615"),
			(b"%+08.2f", (words(bits(1.25)),), b"+0001.25"), (b"% a", (words(bits(1)),), b" 0x8p-3"),
			(b"%+G/%+e", (words(INF | SIGN), words(INF+1)), b"-INF/+nan"),
			(b"[%*.*s]", (-10, 4, SOURCE), b"[Q5 p      ]"), (b"%r~%Q", (), b"%r~%Q"),
			(b"a%hhn%hn%n%lln%jnz", (COUNT, COUNT+8, COUNT+16, COUNT+24, COUNT+32), b"az")):
		execute(pair, name, fmt, *args, expected=expected)
		if b"%hhn" in fmt:
			for i, size in enumerate((1, 2, 4, 8, 8)):
				require(segment(pair.original, COUNT+8*i, 8) == (1).to_bytes(size, "little")+b"\x7e"*(8-size))
	for n, fmt in enumerate((b"[%n]", b"[%ln]", b"[%zn]", b"[%tn]", b"[%Ln]")):
		execute(pair, name, fmt, COUNT+8*n, expected=b"[]")
		require(pair.original.read(COUNT+8*n) == 1)
	for fmt, args in ((b"%", ()), (b"bad%3", ()), (b"%h", ()), (b"%.-", ()), (b"% %", ()),
			(b"%-000--++## 9.2x", (5,)), (b"%10n!", (COUNT,)), (b"%.0p", (0,)),
			(b"%.21474836470s", (SOURCE,)), (b"%4294967296.3d", (13,))):
		execute(pair, name, fmt, *args)


def cases(pair, name):
	for length, code, sign, options in product((b"", b"h", b"hh", b"l", b"ll", b"j", b"z", b"t", b"L"),
			(b"d", b"i", b"u", b"x", b"X", b"o"), (0, 1), (b"", b"+0#25", b"- 20.10", b".0", b" 13")):
		value = 0xfedcba987654fedc if sign else 0
		arg = words(value) if length in (b"j", b"ll") else value
		execute(pair, name, b"%"+options+length+code, arg)
	for width, precision, code in product((0, -23, 3, 25), (-1, 0, 3, 11), "csdpuoxX"):
		value = SOURCE if code == "s" else 0x1234
		execute(pair, name, b"%#0*.*"+code.encode(), width, precision, value)
	for code, value, options in product("aeAgGEFf", (bits(1.25), 0, SIGN, INF+1, bits(-9.75), INF-1, 1),
			(b"", b"+0#20.3", b" 12.0", b"-20.9", b"05.1L")):
		execute(pair, name, b"%"+options+code.encode(), words(value))
	for width, precision, value in product((0, -8, 21), (-3, 0, 1, 5), (0, 0xff00aabbccddeeff)):
		args = (width, precision, words(value), 42, words(bits(-1.5)), SOURCE, 0x21)
		execute(pair, name, b"%#*.*llx:%u -> %04.2f %s%c", *args)
		if name == "format_fields":
			execute(pair, name, b"%#*.*llx:%u -> %04.2f %s%c", *args, offset=4)


def failures(pair):
	def sink(m, ctx, byte, *_):
		m.events.append((ctx, byte))
		return ctx+1 if len(m.events) <= capacity else 0

	for fmt, values in ((b"A%+07d|%-10.2s|%#12.4x!", (-7, SOURCE, 13)),
			(b"[%020.6e] [%-15.5f]", (words(bits(1.25)), words(bits(0.001)))),
			(b"%.12f%f%% [%s]", (words(bits(10000)), words(bits(0.125)), SOURCE))):
		output = execute(pair, "format_fields", fmt, *values)
		with pair.intercept("format_put"):
			pair.mock("format_put", sink)
			for capacity in range(len(output)+1):
				prepare(pair, fmt)
				pair.write(FIELD, ARGUMENTS)
				pair.write(ARGUMENTS, b"".join(arg.to_bytes(4, "little") for arg in pack_args(values)))
				result = pair.call("format_fields", WRITER, CURSOR, TEXT, FIELD, results=1)
				require(result == (len(output) if capacity == len(output) else 0xffffffff))
				require(pair.original.events == [(CURSOR+i, byte) for i, byte in enumerate(output[:capacity+1])])


def public_failure(pair):
	# The wrapper always writes a terminator, even when the writer fails.
	def sink(m, ctx, byte, *_):
		dest = m.read(ctx)
		m.events.append((dest, byte))
		if dest == DEST+capacity:
			return 0
		m.write(dest, byte, 1)
		m.write(ctx, dest+1)
		return ctx

	with pair.intercept("format_put"):
		pair.mock("format_put", sink)
		for capacity in range(13):
			prepare(pair, b"temp=%04d%s")
			result = pair.call("format", DEST, TEXT, 25, SOURCE, results=1)
			require(result == 0xffffffff)
			expected = b"temp=0025Q5 print"[:capacity]+b"\0\x7e"
			require(segment(pair.original, DEST, len(expected)) == expected)


def mixed(pair, rng, count, name):
	for _ in range(count):
		fields, args = [], []
		for _ in range(rng.randrange(2, 8)):
			code = rng.choice("cisupodxXafEG%")
			flags = rng.choice(("", "#", "0+", "- ", "#0", " -#0"))
			size = rng.choice(("", "4", "12", "*"))
			precision = rng.choice(("", ".", ".1", ".8", ".*"))
			if size == "*":
				args.append(rng.randrange(-18, 19))
			if precision == ".*":
				args.append(rng.randrange(-3, 21))
			length = ""
			if code in "diuoxX":
				length = rng.choice(("", "hh", "h", "l", "ll", "j", "t", "z"))
				args.append(words(rng.getrandbits(64)) if length in ("j", "ll") else rng.getrandbits(32))
			elif code in "afEG":
				args.append(words(rng.getrandbits(64)))
			elif code == "s":
				args.append(SOURCE+rng.randrange(4))
			elif code != "%":
				args.append(rng.getrandbits(32))
			fields.append("%"+flags+size+precision+length+code)
		execute(pair, name, "|".join(fields).encode(), *args, offset=rng.choice((0, 4)) if name == "format_fields" else 0)


def verify_limits(pair):
	rng = Random(0x24e90)
	with writer_pointer(pair, "format_fields"):
		mixed(pair, rng, 2500, "format_fields")
	mixed(pair, rng, 2500, "format")


def verify(pair):
	pair.reset(Random(0x43684).randbytes(65536))
	with writer_pointer(pair, "format_fields"):
		examples(pair, "format_fields")
		cases(pair, "format_fields")
		failures(pair)
	examples(pair, "format")
	cases(pair, "format")
	public_failure(pair)
