"""Compare script decoding at the dispatch boundary, including every present field."""
from itertools import product
from random import Random
from struct import pack

from machine import require
import reports

SCRIPT = 0x20004a00
TEXT_FLAG, ERRORS, LINE = 0x20002445, 0x20002448, 0x200024b0
DEBUG = 0x20002027


def as_float(value):
	return int.from_bytes(pack("<f", value), "little")


def capture(m, slot, *_):
	# A command on the stack only defines the fields named by its masks.
	fields, extra = m.read(slot, 2), m.read(slot+2, 2)
	words = {}
	for label, bit, offset, size in (
			("N", 1, 4, 2), ("M", 2, 6, 2), ("G", 4, 8, 2), ("T", 512, 88, 1),
			("X", 8, 12, 4), ("Y", 16, 16, 4), ("Z", 32, 20, 4), ("E", 64, 24, 4),
			("F", 256, 28, 4), ("S", 1024, 32, 4), ("P", 2048, 36, 4)):
		if fields & bit:
			words[label] = m.read(slot+offset, size)
	for label, bit, offset in (("I", 1, 40), ("J", 2, 44), ("R", 4, 48), ("argument", 0x7f8, 52)):
		if extra & bit:
			words[label] = m.read(slot+offset)
	if fields & 0x8000:
		words["text"] = m.string(m.read(slot+84))
	m.events.append(("dispatch", fields, extra, m.read(slot+89, 1), words))


def script(pair, text):
	pair.write(SCRIPT, text + b"\0")
	pair.call("ascii_command", SCRIPT, limit=500000)
	events = pair.original.events
	commands = [row for row in events if row[0] == "dispatch"]
	require([row[0] for row in events if row[0] in ("dispatch", "idle")] == ["dispatch", "idle"]*len(commands))
	require(all(row[3] == 1 for row in commands))
	return [row[4] for row in commands]


def checksum(line):
	value = 0
	for ch in line:
		value ^= ch
	return value


def examples(pair):
	require(script(pair, b"g1 X 2y-3.5 z.125;M105\nT2") ==
		[dict(G=1, X=as_float(2), Y=as_float(-3.5), Z=as_float(0.125)), dict(T=2)])
	require(script(pair, b"G33 D1C2H3A4B5K6L7O8") == [dict(G=33, argument=as_float(8))])
	require(script(pair, b"M117 ready to print*123") == [dict(M=117, text=b"ready to print")])
	require(script(pair, b"M23 one.g two.g") == [dict(M=23, text=b"one.g")])
	require(script(pair, b"M 117 message") == [dict(M=117, text=b"117 message")])
	require(script(pair, b"N65536 M500 S-1") == [dict(N=0, M=500, S=0xffffffff)])
	require(pair.original.read(LINE) == 65536)
	require(script(pair, b"G28X Y Z") == [dict(G=28, X=0, Y=0, Z=0)])
	require(script(pair, b"G1" + b" "*77 + b"M105") == [dict(G=1), dict(M=105)])
	pair.write(ERRORS, 254, 1)
	require(not script(pair, b"X10\nQ\n(ignored)"))
	require(pair.original.read(ERRORS, 1) == 1)
	require(reports.output(pair.original) == b"Error:Format error\n"*3)
	require(script(pair, b"G90") == [dict(G=90)])
	require(not pair.original.read(ERRORS, 1))
	require(not script(pair, b"g1*0"))
	require(reports.output(pair.original) == b"Error:Wrong checksum\n")


def verify(pair):
	rng = Random(0x26fd4)
	pair.reset()
	pair.write(DEBUG, 4, 1)
	with pair.intercept("dispatch_command", "idle_service", "buffer_write"):
		reports.configure(pair, True)
		pair.mock("dispatch_command", capture)
		pair.mock("idle_service", lambda m, *_: m.events.append(("idle",)))
		examples(pair)
		for ch, arg in product(range(1, 256), (b"", b"   -215.75")):
			script(pair, b"G2 " + bytes([ch]) + arg + b"\nM105")
		for code, sep, body in product((20, 23, 28, 29, 30, 32, 36, 117, 118, 256),
				(b"", b" ", b"   "), (b"", b"/FOLDER/A.g", b"A B*C", b"p%g", b"x (y)")):
			pair.write(TEXT_FLAG, 0, 1)
			script(pair, b"m" + str(code).encode() + sep + body)
			require(pair.original.read(TEXT_FLAG, 1) == int(code not in (118, 256)))
		for prefix in (b"", b" ", b"N1 G90", b"g1 x1.5", b"G1E.5F800", b"M500"):
			for diff in (0, 1, 256, -256):
				script(pair, prefix+b"*"+str(checksum(prefix)+diff).encode())
		for length in (0, 1, 2, 78, 79, 80, 81, 158, 159, 256):
			for ch in (b" ", b"a", b";", b"\n"):
				script(pair, ch*length+b"\nM500")
		for debug in (0, 4):
			pair.write(DEBUG, debug, 1)
			for _ in range(500):
				parts = []
				for _ in range(rng.randrange(1, 14)):
					key = rng.choice(b"GMTNXYZEFSPIRJDCHABKLOgmtnxyzefspirjdchabkloQ()%;\r\n")
					value = rng.choice((b"", b" .25", b" 65535", b"-1.75", b"2147483648", b"0", b"42"))
					parts.append(bytes([key])+value)
				script(pair, b" ".join(parts))
