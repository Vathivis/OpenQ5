"""Receive generated files, close the SD handle and compare all stored bytes."""
from itertools import product
from random import Random
from struct import pack

from machine import require
from sd_browser_start import mock_calls
from sd_files import FILE
from sd_names import NAME_SERVICES, conversion
from sd_open import opened, read, close
from sd_streams import blank
from transfer_buffer import BASE, frame, serial_ready
from transfer_receive import receive, RECEIVED
from transfer_startup import ticks
from transfer_status import STATE

UPLOAD, DATA, COUNT, SIZE = BASE+0x3d8, BASE+4, BASE+0x204, BASE+0x228
RESULT, SECONDS, BYTES, LAST = BASE+0xb10, BASE+0xb14, BASE+0xb18, BASE+0xb20
PATH, FAILED = BASE+0xb50, BASE+0x600
SCREENS = {"menu_clear": 0, "dialog_screen": 1}
NAME = b"part 02.gcode"


def setup(pair, kind=2, cluster_size=1):
	pair.reset()
	serial_ready(pair)
	card = blank(pair, kind, cluster_size)
	pair.write(FILE, bytes(0x228))
	conversion(pair)
	mock_calls(pair, SCREENS, {})
	return card


def start(name, size):
	return frame(2, pack("<BI", len(name), size)+name)


def chunk(sequence, data, final):
	return frame(3, pack("<I", sequence | (0x80000000 if final else 0))+data)


def stored(pair, name, data):
	require(pair.call("file_close", UPLOAD, results=1) == 0)
	require(opened(pair, b"1:/"+name) == 0)
	read(pair, data, len(data)+1)
	close(pair)


def sessions(pair, rng):
	for kind, cluster_size, n in product((1, 2, 3), (1, 4), (0, 1, 7, 511, 512, 513, 1015, 1024, 2017, 3451)):
		setup(pair, kind, cluster_size)
		data = rng.randbytes(n)
		name = NAME if n % 2 else b"TEST.GCO"
		with ticks(pair, start=0xfffffff0, step=250 if n < 512 else 3100):
			require(not receive(pair, start(name, n)))
			m = pair.original
			require(m.read(STATE, 1) == 16 and m.read(RESULT) == 1 and m.read(SIZE) == n)
			require(m.read(BASE) == UPLOAD and m.string(PATH) == b"1:/"+name)
			require(m.read(LAST) == 0xffffffff and not m.read(FAILED, 1))
			require([e for e in m.events if e[0] in SCREENS] == [("menu_clear",), ("dialog_screen", 5)])
			require([e[1] for e in m.events if e[0] == "write" and isinstance(e[1], int) and e[1] >= 0x40000000]
				== [0x4000000c, 0x4000080c, 0x40000c0c])
			width = rng.choice((225, 512, 767, 1015))
			for idx, off in enumerate(range(0, max(1, n), width)):
				last = off+width >= n
				packet = chunk(idx, data[off:off+width], last)
				edge = rng.randrange(1, len(packet))
				receive(pair, packet[:edge])
				require(m.read(RECEIVED, 2) == edge)
				receive(pair, packet[edge:])
				require(m.read(RECEIVED, 2) == 0 and m.read(RESULT) == (3 if last else 1))
				require(m.read(LAST) == idx + (last << 31))
				require(m.read(COUNT) == (0 if last else (off+width) % 512))
			require(m.read(STATE, 1) == 14 and m.read(BYTES) == n)
			require(m.read(SECONDS) == (1 if n < 512 else 3))
			stored(pair, name, data)


def framing(pair):
	for n in (1, 3, 5, 10, 29):
		data = b"abc\xfc\xa5def"
		name = b"x"*n
		setup(pair)
		receive(pair, start(name, 0)+chunk(0, data[:3], False)+chunk(1, data[3:], True))
		require(pair.original.read(BYTES) == len(data))
		stored(pair, name, data)
	for name in (b"", b"?", b"BAD?", b"missing/dir.gco"):
		setup(pair)
		receive(pair, start(name, 100))
		m = pair.original
		require(m.read(RESULT) == 2 and m.read(FAILED, 1) == 1)
		require([e for e in m.events if e[0] in SCREENS] == [("menu_clear",), ("dialog_screen", 5)])
	for malformed in (b"", b"\x04", b"\x02\0\0\0\0", b"\x01\0\0\0\0AB", b"\x33"+bytes(4)+b"u"*51):
		setup(pair)
		receive(pair, frame(2, malformed))
		require(not pair.original.read(RESULT) and not pair.original.read(BASE))


def failures(pair):
	for seq in (0, 2, 100, 0x7fffffff):
		setup(pair)
		receive(pair, start(NAME, 512))
		receive(pair, chunk(0, b"abc", False))
		receive(pair, chunk(seq, b"def", True))
		m = pair.original
		require(m.read(RESULT) == 2 and not m.read(COUNT) and not m.read(DATA, 512))
		require(m.read(STATE, 1) == 14 and m.read(LAST) == 0)

	# Return an error or accept fewer bytes, both on a full sector and
	# on the final partial write. Write counts reside in private stack slots.
	for n, error in product((1, 511, 512, 513), (0, 1, 7)):
		setup(pair)
		receive(pair, start(NAME, n))

		def fail(m, file, source, count, done):
			require(file == UPLOAD and source == DATA)
			m.events.append(("file_write", count, error))
			m.write(done, count-1)
			return error

		with pair.intercept("file_write"):
			pair.mock("file_write", fail)
			receive(pair, chunk(0, b"a"*n, True))
		m = pair.original
		require(m.read(RESULT) == 2 and m.read(STATE, 1) == 14 and not m.read(DATA, 512))
		require(m.read(LAST) == (0xffffffff if n >= 512 else 0x80000000))
	for n in (17, 512):
		setup(pair)
		receive(pair, start(NAME, n))
		pair.write(UPLOAD+6, 0x80, 1)
		receive(pair, chunk(0, b"b"*n, True))
		require(pair.original.read(RESULT) == 2)


def verify(pair):
	with pair.intercept(*NAME_SERVICES, *SCREENS):
		sessions(pair, Random(0x2bd40))
		with ticks(pair):
			framing(pair)
			failures(pair)
