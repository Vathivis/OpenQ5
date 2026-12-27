"""Compare configuration output at each serial port and the path search entry."""
from itertools import product
from random import Random
from struct import pack

from machine import require
import reports
import uart
from sd_position import CONFIG, floating
from sd_scan import BUFFERED
from transfer_buffer import frame, sent, serial_ready

MOTION, MIRROR, TOOLS = 0x20001f18, 0x20009a28, 0x20001324


def configure(pair, mode, count):
	pair.reset()
	pair.write(CONFIG+4, mode, 1)
	pair.write(CONFIG+0x74, bytes([count, 255]))
	pair.write(CONFIG+0x7c, bytes([1, 0x80, 255]))
	pair.write(CONFIG+0xbc, 0xff, 1)
	pair.write(CONFIG+0x64, pack("<ff", 265, 100))
	pair.write(MOTION+0x1b8, pack("<ff", 12.5, 0.125))
	pair.write(MOTION+0x194, pack("<6f", 200, -100, 210, -105, 235.5, -0.5))
	pair.write(MOTION+0x4c, pack("<7f", 1500, 1700, 2200, 3, 1100, 1150, 2000))
	pair.write(MIRROR+0x3e0, pack("<7f", 4, 20, 33, 1.25, 0.25, 0, 44))
	for i in range(5):
		address = TOOLS+156*i
		pair.write(address+0x18, pack("<fff", 45+i, 300+i, 5+i))
		pair.write(address+0x94, floating(1.75+i))


def check_lines(data, mode, count):
	lines = data.splitlines()
	total = count if count < 128 else 0
	require(len(lines) == 45+(mode != 3)+5*total)
	require(all(line.startswith(b"Config:") for line in lines))
	require(lines[0] == b"Config:InputBuffer:95")
	require(lines[1] == b"Config:NumExtruder:%d" % (count if count < 128 else count-256))
	require(b"Config:HeatedBed:-1" in lines and b"Config:ZProbe:255" in lines)
	require(b"Config:YHomeDir:-128" in lines and b"Config:ZHomeDir:-1" in lines)
	require((b"Config:PrinterType:Delta" in lines) == (mode == 3))
	require((b"Config:JerkZ:" in data) == (mode != 3))
	require(b"Config:ZMax:235.00" in lines and b"Config:ZSize:235.50" in lines)
	for i in range(total):
		base = b"Config:Extr.%d:" % (i+1)
		require(lines[len(lines)-5*(total-i):][:5] == [base+label+b":%d.%02d" % (value, fraction)
			for label, value, fraction in ((b"Jerk", 5+i, 0), (b"MaxSpeed", 45+i, 0),
				(b"Acceleration", 300+i, 0), (b"Diameter", 1+i, 75), (b"MaxTemp", 265, 0))])


def serial_reports(pair):
	for mode, count in product((0, 3, 4, 255), (0, 1, 2, 5, 128, 255)):
		configure(pair, mode, count)
		uart.configure(pair)
		serial_ready(pair)
		pair.call("report_config", limit=4000000)
		direct = sent(pair.original, uart.USART3)
		check_lines(direct, mode, count)
		require(direct.count(b"\r\n") == len(direct.splitlines()))
		pair.write(BUFFERED, 1, 1)
		pair.call("report_config", limit=4000000)
		require(sent(pair.original) == b"".join(frame(2, line+b"\n") for line in direct.splitlines()))


def values(pair, rng):
	# A packet event preserves each print call, including the one-byte colon.
	edges = (0, 0x80000000, 1, 0x7fffff, 0x800000, 0x3f800000, 0x7f800000, 0xff800000, 0xffc00001)
	with pair.intercept("buffer_write"):
		for i in range(64):
			count = i % 6
			configure(pair, i % 4, count)
			for address, words in ((MOTION+0x194, 6), (MOTION+0x1b8, 2), (CONFIG+0x64, 2),
					(MIRROR+0x3e0, 7), (MOTION+0x4c, 7), (TOOLS, 39*count)):
				for j in range(words):
					bits = rng.choice(edges) if i < 16 else rng.getrandbits(32)
					pair.write(address+4*j, bits)
			reports.configure(pair, True)
			pair.call("report_config", limit=6000000)
			require(pair.original.events.count(("packet", b":")) == count*5)


def paths(pair, rng):
	pair.reset()
	for align, length in product(range(4), (0, 1, 3, 31, 255, 512)):
		address = 0x20003000+align
		path = bytes(rng.randrange(1, 256) for _ in range(length))+b"\0"
		pair.write(address, path+b"last/\0")
		for ch in (0, -1, 47, 92, 0x100, -257, path[0], path[length//2] | 256, path[length-1]):
			index = path.rfind(bytes([ch & 255]))
			actual = pair.call("path_last", address, ch, results=1)
			require(actual == (address+index if index >= 0 else 0))
	path = bytes(range(1, 256))*2+b"\0"
	pair.write(0x20005000, path)
	for ch in range(256):
		require(pair.call("path_last", 0x20005000, ch, results=1) == 0x20005000+path.rfind(bytes([ch])))


def verify(pair):
	rng = Random(0x18c8c)
	paths(pair, rng)
	serial_reports(pair)
	values(pair, rng)
