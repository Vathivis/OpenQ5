"""Compare name conversion, short aliases, VFAT entry matching and directory paths."""
from itertools import chain, product
from random import Random
from struct import pack

from machine import require
from sd_blocks import BLOCK_SERVICES, VOLUME, DIR, WINDOW, header, intercept, media
from sd_files import link

SHORT, LONG, PATH, CURSOR = 0x20004900, 0x20004a00, 0x20004d00, 0x20004800
NAME_SERVICES = (*BLOCK_SERVICES, "spi_read")
TABLE, TABLE_SIZE = 0x601000, 0x2000a640


def conversion(pair):
	# A synthetic two-way table. Include a last key that cannot be reached
	# because the stock binary search rounds down and retains the midpoint.
	encoded = [(0x80, 0x20ac), (0xff, 0x100), (0x8140, 0x4e2d), (0x817e, 0x4e00),
		(0x8180, 0xe4), (0x8290, 0x190), (0xe5a1, 0xc4), (0xfefe, 0x5000)]
	decoded = sorted((b, a) for a, b in encoded)
	records = decoded + encoded
	pair.write(TABLE_SIZE, len(records)*4)

	def read(m, dest, address, count, _):
		require(count == 4 and TABLE <= address < TABLE+len(records)*4 and address % 4 == 0)
		m.events.append(("spi", address, count))
		m.write(dest, pack("<HH", *records[(address-TABLE)//4]))

	pair.mock("spi_read", read)
	return decoded, encoded


def directory(start=0, long_name=LONG):
	return pack("<IHHIIIIIIHxx", VOLUME, 7, 0x7f, start, 8, 9, WINDOW+32, SHORT, long_name, 0x1234)


def characters(pair):
	for code in chain(range(0x198), range(0x3a0, 0x460), range(0x2160, 0x2182),
			range(0xff40, 0xff60), (0x8000, 0xd800, 0xffff)):
		pair.call("fat_upper", code, results=1)
	for direction, records in enumerate(conversion(pair)):
		for i, (code, value) in enumerate(records):
			expected = value if i < len(records)-1 else 0
			require(pair.call("fat_convert", code, direction, results=1) == expected)
			if not expected:
				require(len(pair.original.events) == 16)
		for code in (0, 32, 127, 0x1800, 0xffff):
			require(pair.call("fat_convert", code, direction, results=1) == (code if code < 128 else 0))
			require(len(pair.original.events) == (0 if code < 128 else 16))


def components(pair):
	rng = Random(0xabcc)
	pair.write(DIR, directory())

	def parse(path):
		pair.write(PATH, path+b"\0")
		pair.write(CURSOR, PATH)
		pair.write(SHORT, rng.randbytes(12))
		pair.write(LONG, rng.randbytes(512))
		return pair.call("fat_component", DIR, CURSOR, results=1, limit=500000)

	for path, alias, flags in ((b"Q5.CFG", b"Q5      CFG", 4), (b"q5.cfg", b"Q5      CFG", 28),
			(b"Q5.Cfg", b"Q5      CFG", 6), (b"/Q5.cfg/next", b"Q5      CFG", 16),
			(b"  .Test..cfg. ", b"TEST    CFG", 7), (b"1,2+3.4", b"1_2_3   4  ", 7),
			(b"longername.gcode", b"LONGERNAGCO", 7), (b"ABC.DEF\tjunk", b"ABC     DEF", 4),
			(b"\x81\x80.txt", b"\x05\xa1      TXT", 6), (b"1234567\x81@.x", b"1234567 X  ", 7)):
		require(parse(path) == 0, path)
		require(pair.original.cpu.mem_read(SHORT, 12) == alias+bytes([flags]), path)
	for path in (b"", b"/", b"...", b" . .", b"bad:ext", b"*", b"\x81", b"\x81?", b"\x81\x7f",
			b"\x81\xff", b"\x81\xfe", b"A"*256, b"\xfe\xfe", b"////\\"):
		require(parse(path) == 6, path)
	for n in (1, 7, 8, 9, 12, 13, 14, 255):
		require(parse(b"a"*n) == 0)
		require(pair.original.read(CURSOR) == PATH+n+1)
	for code in range(256):
		parse(b"X" + bytes([code]) + b"Y.cfg")
	for path in (b"\x80", b"\xff", b"\x81@", b"\x81~", b"\x82\x90", b"//.A.  .B.ext", b".hidden",
			b"a\x81@.xx\x81@", b"\x81@\\z", b"1.2.3", b"12345678.a", b"12345678\x81@"):
		parse(path)
	alphabet = b"abcABC123  ._.+[]^$#;=,"
	for _ in range(200):
		parse(bytes(rng.choice(alphabet) for _ in range(rng.randint(1, 40))))


def short_entry(alias, cluster=2, size=7, attr=32):
	require(len(alias) == 11)
	return pack("<11sB8xH4xHI", alias, attr, cluster >> 16, cluster & 65535, size)


def long_entries(text, alias):
	check = 0
	for c in alias:
		check = ((check // 2) + (check & 1)*128 + c) % 256
	units = list(map(ord, text))
	if len(units) % 13:
		units.append(0)
	units += [65535]*(-len(units) % 13)
	parts = []
	for i in range(0, len(units), 13):
		part = units[i:i+13]
		entry = pack("<B5H3B6HH2H", i//13+1 | (64 if i+13 == len(units) else 0),
			*part[:5], 15, 0, check, *part[5:11], 0, *part[11:])
		parts.insert(0, entry)
	return b"".join(parts)


def lookup(pair):
	alias = b"FILE~1  GCO"
	record = short_entry(alias)
	trash = b"\xe5" + bytes(31)
	for text in ("Size Test.gco", "Two name entries.gcode", "a"*26, "b"*27, "c"*240,
			"ä test.gco", "中 test.gco"):
		lfn = long_entries(text, alias)
		for fault in ("none", "checksum", "sequence", "letter", "deleted", "volume"):
			entries = bytearray(lfn + record)
			if fault == "checksum":
				entries[-32] = 88
			elif fault == "sequence":
				entries[0] += 1
			elif fault == "letter":
				entries[1] = 42
			elif fault == "deleted":
				entries[-32] = 229
			elif fault == "volume":
				entries[-21] = 8
			pair.write(VOLUME, header())
			pair.write(DIR, directory())
			pair.write(SHORT, alias + b"\x01")
			pair.write(LONG, text.upper().encode("utf-16le") + b"\0\0")
			raw = (trash*8 + entries).ljust(1024, b"\0")
			media(pair, {74: raw[:512], 75: raw[512:]})
			code = pair.call("fat_find", DIR, results=1, limit=1000000)
			require(code == (0 if fault == "none" else 4), text, fault)
			if not code:
				require(pair.original.read(DIR+32, 2) == 8)
				require(pair.original.read(DIR+6, 2) == 8+len(lfn)//32)
	for start, error in ((1, 2), (4096, 2), (0, 4), (2, 4)):
		pair.write(VOLUME, header())
		pair.write(DIR, directory(start, 0))
		pair.write(SHORT, alias+b"\0")
		fat = bytearray(512)
		link(fat, 2, 2, 0xffff)
		media(pair, {74: trash*16, 75: trash*16, 76: trash*16, 10: bytes(fat)})
		require(pair.call("fat_find", DIR, results=1) == error)
	# A broken long entry can still match its short alias unless conversion
	# lost information. An exact 13-character name needs no padding.
	for fault, lossy in product(("padding", "zero", "oversize", "checksum"), (0, 1)):
		part = bytearray(long_entries("fixture", alias))
		if fault == "padding":
			part[30] = 0
		elif fault == "zero":
			part[0] = 64
		elif fault == "oversize":
			part[0] = 85
		else:
			part[13] ^= 1
		pair.write(VOLUME, header())
		pair.write(DIR, directory())
		pair.write(SHORT, alias + bytes([lossy]))
		pair.write(LONG, "fixture\0".encode("utf-16le"))
		media(pair, {74: bytes(part + record).ljust(512, b"\0")})
		require(pair.call("fat_find", DIR, results=1) == (4 if lossy else 0))
		require(pair.original.read(DIR+32, 2) == 65535)
	for following, status in ((0, 2), (1, 2), (0xffff, 4), (3, 0)):
		fat = bytearray(512)
		link(fat, 2, 2, following)
		pair.write(VOLUME, header(sector=76, dirty=1) + trash*16)
		pair.write(DIR, directory(2))
		pair.write(SHORT, alias+b"\0")
		media(pair, {10: bytes(fat), 77: record.ljust(512, b"\0")})
		require(pair.call("fat_find", DIR, results=1) == status)
		require(pair.original.events[0][:4] == ("write", WINDOW, 76, 1))


def paths(pair):
	trash = b"\xe5" + bytes(31)
	alias = b"FILE~1  GCO"
	name = "My print file.gcode"
	folder = short_entry(b"PRINTS     ", 5, 0, 16)
	root = (folder + short_entry(b"PLAIN   TXT")).ljust(512, b"\0")
	parts = long_entries(name, alias)
	first = trash*15 + parts[:32]
	last = (parts[32:] + short_entry(alias, 11)).ljust(512, b"\0")
	for kind, size in product((1, 2, 3), (1, 2)):
		root_lba = 76 if kind == 3 else 74
		head = 76 + 3*size
		tail = head+1 if size == 2 else 76 + 7*size
		fat = bytearray(512)
		link(fat, kind, 5, 9)
		sectors = {root_lba: root, head: first, tail: last, 10: bytes(fat)}
		for path, code in ((b"/", 0), (b"", 0), (b"//", 6), (b"/PRINTS//My print file.gcode", 0),
				(b"prints\\FILE~1.GCO", 0), (b"prints/mY Print FILe.gCode", 0), (b"/missing", 4),
				(b"NO/file", 5), (b"plain.txt/file", 5), (b"prints/", 6), (b"prints/fail", 4),
				(b"prints/bad?", 6), (b"PRINTS", 0), (b"plain.TxT", 0)):
			pair.write(VOLUME, header(kind, size=size))
			if kind == 3:
				pair.write(VOLUME+40, 2)
			pair.write(DIR, directory())
			pair.write(PATH, path+b"\0")
			media(pair, sectors)
			require(pair.call("fat_walk", DIR, PATH, results=1) == code, path)
			if not code and len(path) <= 1:
				require(not pair.original.read(DIR+20))
		for failed in sectors:
			if size == 2 and failed == 10:
				continue
			pair.write(VOLUME, header(kind, size=size))
			if kind == 3:
				pair.write(VOLUME+40, 2)
			pair.write(DIR, directory())
			pair.write(PATH, b"/PRINTS/My Print File.gcode\0")
			media(pair, sectors, fail=("read", failed))
			require(pair.call("fat_walk", DIR, PATH, results=1) == 1)


def verify(pair):
	pair.reset(Random(0xa280).randbytes(65536))
	with intercept(pair, *NAME_SERVICES):
		characters(pair)
		components(pair)
		lookup(pair)
		paths(pair)
