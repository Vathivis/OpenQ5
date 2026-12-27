"""Read synthetic resume records through FAT and compare EEPROM and motion state."""
from itertools import product
from random import Random
from struct import pack

from machine import require
from nv_bus import INPUT, bits
from settings import MIRROR, configure
from sd_blocks import VOLUME, LOCKS, header
from sd_files import FILE
from sd_names import NAME_SERVICES, conversion, short_entry
from sd_open import prepare
from sd_position import CURRENT, AXES, FIRST, SECOND, BED, OFFSET, RECORD, floating, record

PATH, HANDLE = 0x20001ce0, 0x20001cf0
TOOL, SCALE, PLANNED, DEST = 0x20001748, 0x20001f4c, 0x20001fac, 0x20001fbc
KEYS = (b"P:", b"T0:", b"T1:", b"B:", b"FanSp:", b"h:", b"m:", b"Z:", b"F:", b"C:")
FIELDS = (0x470, 0x46c, 0x46e, 0x46b, 0x494, 0x496, 0x49a, 0x461, 0x469, 0x44c)
SIZES = (4, 2, 2, 1, 1, 2, 1, 4, 2, 1)
EXAMPLE = b"P:12345|T0:212.50|T1:45.00|B:56.90|FanSp:140|h:14|m:59|Z:-2.75|F:2700|C:1|"
VALUES = (12345, 212, 45, 56, 140, 14, 59, floating(-2.75), 2700, 0xa8)


def fixture(pair, data, kind=2, *, fail=None, scale=80):
	pair.reset()
	root, sector = (76, 77) if kind == 3 else (74, 76)
	entry = short_entry(b"REC     TXT", sector-74, len(data)) if data is not None else b""
	blocks = {root: entry.ljust(512, b"\0"), sector: (data or b"").ljust(512, b"\0")}
	prepare(pair, header(kind, entries=4000), blocks, fail=fail)
	if kind == 3:
		pair.write(VOLUME+40, 2)
	conversion(pair)
	pair.write(HANDLE, b"\xdd"*0x228)
	pair.write(PATH, b"1:/REC.TXT\0")
	pair.write(TOOL, FIRST)
	pair.write(SCALE, floating(scale))
	record(pair, 0x57, 123, words=(1, 2, 3, 4, 5, 6, 7))
	configure(pair)
	return pair.original


def load(pair, limit=2000000):
	pair.call("load_resume_file", limit=limit)
	m = pair.original
	require(not m.read(HANDLE) and not m.read(LOCKS) and not m.read(LOCKS+12))
	return [e for e in m.events if e[0] in ("store", "load")]


def complete(pair):
	for kind in (1, 2, 3):
		m = fixture(pair, EXAMPLE, kind)
		events = load(pair)
		require([e[1] for e in events if e[0] == "load"] == [0x470, 0x461])
		require([(e[1], e[2]) for e in events if e[0] == "store"] == [
			(offset, value.to_bytes(n, "little")) for offset, value, n in zip(FIELDS, VALUES, SIZES)])
		require(m.read(FIRST, 1) == 1 and m.read(HANDLE+8) == len(EXAMPLE))
		require(m.read(CURRENT+8) == m.read(CURRENT+20) == floating(-2.75))
		require(m.read(PLANNED) == m.read(DEST) == (-220 & 0xffffffff))
		require(tuple(m.read(MIRROR+offset, n) for offset, n in zip(FIELDS, SIZES)) == VALUES)
		# Even unchanged values are written again, in the same order.
		require([e[:3] for e in load(pair)] == [e[:3] for e in events])
		pair.call("resume_position", FILE)
		require(m.read(FILE+OFFSET) == 12345 and m.read(AXES+8) == floating(-2.75))
		require(m.read(AXES+16) == floating(2700) and m.read(BED+12) == floating(56))
		require(m.read(FIRST+12) == floating(212) and m.read(SECOND+12) == floating(45))


def fields(pair, rng):
	for key, value in product(KEYS, (b"", b"7", b"42", b"127", b"65536", b"0123456789", b"12345678901",
			b"-34", b"  +3", b"1.50", b".5e+4", b"-0", b"junk", b"4294967296", b"\0no", b"0x10")):
		m = fixture(pair, b"prefix"+key+value+b"|"+key+b"1|")
		events = load(pair)
		expected = [] if key == b"C:" else [FIELDS[KEYS.index(key)]]
		require([e[1] for e in events if e[0] == "store"] == expected+[0x44c])
		if value == b"12345678901" and key == b"P:":
			require(m.read(MIRROR+0x470) == 1234567890)
		if value == b"42" and key == b"C:":
			require(m.read(FIRST, 1) == 42)

	for size in (0, 1, 2, 3, 4, 5, 89, 90, 91, 94, 95, 96, 97, 98, 99, 100, 101, 200):
		m = fixture(pair, b"x"*size+b"P:12|")
		events = load(pair)
		require(m.read(HANDLE+8) == min(size+5, 100))
		require(len(events) == (3 if size <= 98 else 1))
	for x, scale in product((b"1.01", b"-12.4", b"-.25", b"3.12e+3", b"-inf", b"nan", b"7.2e100", b"1e-40"),
			(0, 1, 3.75, -80, 99999)):
		m = fixture(pair, b"Z:"+x+b"|", scale=scale)
		load(pair)
		require(m.read(PLANNED) == m.read(DEST) and m.read(CURRENT+8) == m.read(MIRROR+0x461))
	for _ in range(384):
		keys = rng.choices(KEYS, k=rng.randrange(1, 13))
		data = b"|".join(key+str(rng.randrange(-999999, 1000000)).encode() for key in keys)
		fixture(pair, data, rng.randrange(1, 4))
		load(pair)


def errors(pair):
	for data, failure, opened in ((None, None, False), (EXAMPLE, ("read", 74), False),
			(EXAMPLE, ("read", 76), True), (b"", None, True), (b"none\0P:10|", None, True)):
		m = fixture(pair, data, fail=failure)
		events = load(pair)
		require([e[1] for e in events] == ([0x44c] if opened else []))
		require(m.read(RECORD, 1) == (0xa8 if opened else 0x57))


def bus(pair):
	m = fixture(pair, EXAMPLE)
	# Exercise the common EEPROM routines. Each byte write receives three
	# ACKs. Only the two four-byte fields have a separate readback.
	inputs = []
	for n in SIZES:
		inputs += [0]*3*n
		if n == 4:
			inputs += ([0]*3+bits(0x5c))*4
	pair.feed(INPUT, inputs)
	load(pair, 12000000)
	require(tuple(m.read(MIRROR+offset, n) for offset, n in zip(FIELDS, SIZES)) == VALUES)


def verify(pair):
	with pair.intercept(*NAME_SERVICES):
		with pair.intercept("nv_read", "nv_write"):
			complete(pair)
			fields(pair, Random(0xfea4))
			errors(pair)
		bus(pair)
