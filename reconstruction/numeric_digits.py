"""Verify the double token scanner and the chunks passed to floating arithmetic."""
from itertools import product
from random import Random

from machine import FLASH, require
from numeric_integer import END, TEXT
from numeric_locale import FIELDS

CURSOR, PARTS, POINT = END+16, END+32, END+64
CANARY = 0x7d7d7d7d


def prefix(pair):
	word_cases = (b"", b"?", b".", b".3", b"-.3", b"1e5", b"N", b"no", b"NA", b"nAa", b"nan", b"nan()",
		b"NAN(0)", b"NAN(_a4_Z)x", b"nan(abc", b"nan(+)", b"NaN(\xff)", b"i", b"iN", b"ix", b"ind", b"inf",
		b"InfI", b"Infin", b"infina", b"infini", b"infinit", b"infinitx", b"inFiniTY!", b"0", b"0x", b"0X.",
		b"0x.1", b"0X.9!", b"0x1.", b"0xA", b"0xf", b"0xg", b"0x:", b"0x,..", b"0x,p", b"0x\xff", b"\xff")
	for sign, word, end in product((b"", b"-", b"+", b" \t-", b"\n\f+\r", b"  "), word_cases, (0, END)):
		pair.write(TEXT, sign+word+b"\0")
		pair.write(CURSOR, TEXT)
		pair.write(END, CANARY)
		kind = pair.call("double_prefix", CURSOR, end, results=1)
		m = pair.original
		require(kind in (0, 1, 2, 3, 4, 9, 10, 11))
		require(TEXT <= m.read(CURSOR) <= TEXT+len(sign+word))
		require(m.read(END) == (m.read(CURSOR) if end and (kind & 7) in (0, 3, 4) else CANARY))
		if sign == b"-" and word.lower().startswith(b"nan"):
			require(kind == 4)
		if sign == b"-" and word.lower().startswith(b"inf"):
			require(kind == 11)


def parse(pair, hex_input, data, capacity=2, separator=None, end=END):
	name = "hex_chunks" if hex_input else "decimal_chunks"
	lead = b" \t-0x" if hex_input else b" +"
	pair.write(TEXT, lead+data+b"\0")
	pair.write(END, CANARY)
	pair.write(PARTS-4, b"\x7d"*32)
	pair.write(FIELDS, 1 if separator else 0)
	if separator:
		pair.write(FIELDS+36, POINT)
		pair.write(POINT, separator+b"\0")
	try:
		n = pair.call(name, TEXT, TEXT+len(lead), end, PARTS, capacity, results=1, limit=1200000)
		m = pair.original
		require(0 <= n <= max(1, min(5, capacity)))
		require(m.read(PARTS-4) == CANARY and m.read(PARTS+4*(max(n, 1)+1)) == CANARY)
		require(m.read(FIELDS+36) == (POINT if separator else FLASH+0x58c38))
		if end:
			require(TEXT <= m.read(END) <= TEXT+len(lead+data))
			require((m.read(END) != TEXT) == bool(n))
		else:
			require(m.read(END) == CANARY)
		return [int.from_bytes(m.cpu.mem_read(PARTS+4*i, 4), "little", signed=True) for i in range(n+1)]
	except AssertionError as error:
		raise AssertionError(name, data[:100], capacity, separator, error) from error


def mantissas(pair, rng):
	for hex_input in (False, True):
		marker = b"p" if hex_input else b"e"
		width = 7 if hex_input else 9
		letters = b"0123456789abcdefABCDEF" if hex_input else b"0123456789"
		for word, suffix, end in product((b"", b"...", b"0", b".", b".000", b"1", b"1.", b"1.0", b".1", b".00123000",
				b"00012", b"100.005", b"1.fF", b"g", b"00Aaf", b"\xff", b"1234567890123456789"),
				(b"", marker, marker+b"+", marker+b"-", marker+b"0", marker.upper()+b"-12 ", marker+b"+003",
				marker+b"1000000000", marker+b"-9999999999999999", marker+b"+0x", b"!"), (0, END)):
			parse(pair, hex_input, word+suffix, end=end)
		for capacity, location, trailing, point in product((1, 2, 3, 4, 5, 6), (-1, 0, 1, 2, 12),
				(b"0", b"4", b"5", b"7", b"8", b"9"), (b".", b",")):
			n = min(5, capacity)*width
			main = (b"f" if hex_input else b"9")*n+trailing+b"9999"
			cut = max(0, min(len(main), n+location))
			parse(pair, hex_input, main[:cut]+point+main[cut:]+marker+b"-23", capacity, point)
		for _ in range(260):
			digits = bytes(rng.choices(letters, k=rng.randrange(1, 120)))
			cut = rng.randrange(len(digits)+1)
			text = b"00"+digits[:cut]+b"."+digits[cut:]+marker+str(rng.randrange(-1300, 1301)).encode()
			parse(pair, hex_input, text, rng.randrange(1, 7))
		for capacity in (0, 1, 2, 5, 6):
			for long in (b"0"*512+b"1", b"3"*512, b"."+b"0"*512+b"1", b"0.9"+marker+b"9"*512):
				parse(pair, hex_input, long, capacity)
	require(parse(pair, False, b"012.30e-4") == [-5, 123])
	require(parse(pair, True, b"a.Bcp+5") == [-3, 0xabc])
	require(parse(pair, False, b"9999999995", 1) == [1, 1000000000])
	require(parse(pair, True, b"fffffff8", 1) == [4, 0x10000000])
	require(parse(pair, False, b"12,50", 2, b",") == [-1, 125])


def verify(pair):
	rng = Random(0x42fa8)
	pair.reset(rng.randbytes(65536))
	prefix(pair)
	mantissas(pair, rng)
