"""Check codec boundaries and text callbacks through synthetic fonts and LCD data."""
from itertools import product
from random import Random
from struct import pack

from display_bus import lcd, PANEL
from display_events import item
from display_fixed_test import setup as fixed_font
from display_letters import text_fixture, FONT, TEXT, CURSOR, X
from display_proportional_test import EXTERNAL, RANGES, CHARS, PAINT, GLYPH, external_data, assets
from display_shapes import DRAW, CLIP
from display_visible_test import CURRENT
from machine import FLASH, require


def codecs(pair):
	pair.reset()
	rng = Random(0x394c4)
	for lead in range(256):
		pair.write(TEXT, bytes([lead])+rng.randbytes(3))
		pair.call("utf8_decode", TEXT, results=1)
		pair.call("utf8_size", TEXT, results=1)
		pair.call("byte_decode", TEXT, results=1)
		pair.call("byte_size", TEXT, results=1)
	points = (0, 0x7f, 0x80, 0x7ff, 0x800, 0xd7ff, 0xd800, 0xdfff, 0xe000, 0xfffe, 0xffff, 0x10000, 0xffffffff)
	for code in (*points, *range(0, 65536, 127)):
		for family in ("utf8", "byte"):
			pair.write(TEXT, b"\xcd"*8)
			length = pair.call(family+"_encoded_size", code, results=1)
			require(pair.call(family+"_encode", TEXT, code, results=1) == length)
			require(pair.original.read(TEXT+length, 1) == 0xcd)
			if code <= 65535:
				value = pair.call(family+"_decode", TEXT, results=1)
				require(value == (code if family == "utf8" else code & 255))
	for use_file in (True, False):
		pair.call("text_encoding_file" if use_file else "text_encoding_default")
		data = b"A\xc5\x99\xe2\x82\xac\xff\n\x00"
		pair.write(TEXT, data)
		pair.write(CURSOR, TEXT)
		codes = data if use_file else (65, 0x159, 0x20ac, 1, 10, 0)
		for expected in codes:
			require(pair.call("next_character", CURSOR, results=1) == expected)
		require(pair.call("text_bytes", TEXT, len(codes), results=1) == len(data))


def lines(pair):
	pair.reset()
	with text_fixture(pair):
		pair.call("file_line_width", 0, 13, results=1)
		for data, limit in product((b"", b"\n", b"a\x00bc", b"ab\ncd", b"A\x81@", b"\x81\n\r",
				b"\x81@\x82B\r\n", b"\x80\xff\xfe"), range(-2, 10)):
			pair.write(TEXT, data+bytes(16))
			pair.write(X, pack("<hh", 5, 6))
			pair.call("file_line_width", TEXT, limit, results=1)
			pair.call("file_line_length", TEXT, limit, results=1)
			pair.call("file_line_draw", TEXT, limit)
		pair.write(TEXT, b"ab\x81@\x00")
		pair.write(FONT+16, FLASH+0x7310c)
		require(pair.call("line_length", TEXT, 3, results=1) == 4)
		pair.call("line_width", TEXT, 0, results=1)
		require(pair.original.events == [("width", ord("a"))])
		pair.call("line_width", TEXT, 2, results=1)
		require(pair.original.events[-1] == ("width", 0x8140))


def screen(pair):
	item(pair, 1, (0, 0, 39, 39), 0)
	pair.write(CURRENT, 1, 2)
	pair.write(PANEL, 0x9341, 2)
	pair.write(DRAW+16, CLIP)
	pair.write(DRAW+42, 2, 2)
	pair.write(X, pack("<hh", 1, 1))


def rendered(pair):
	fixed_font(pair)
	screen(pair)
	pair.write(FONT, pack("<II", FLASH+0x7282d, FLASH+0x7295f))
	pair.call("text_encoding_default")
	pair.write(TEXT, b"AB\nC\xc4\x83\x00")
	with lcd(pair):
		pair.call("draw_text", TEXT, limit=500000)
		require(pair.original.events)
		require(pair.original.read(X, 2) == 20)

	pair.reset()
	screen(pair)
	pair.write(DRAW+24, EXTERNAL)
	pair.write(DRAW, pack("<HH", 0, 0xffff))
	pair.write(RANGES, pack("<HHIIHHII", 0x20, 0x7f, CHARS, RANGES+12, 0x8140, 0xfefe, CHARS+8, 0))
	pair.write(CHARS, pack("<BBBxIBBBxI", 8, 8, 1, 0, 16, 16, 2, 0))
	pair.write(PAINT, bytes([0x99, 0x22])*8)
	data = external_data()
	data[EXTERNAL] = pack("<II8xI", FLASH+0x72259, FLASH+0x723c5, FLASH+0x7310c)+data[EXTERNAL][20:]
	pair.write(TEXT, b"A\x81@\x00")
	pair.call("text_encoding_file")
	pair.feed(0x40003808, [2, 1]*36)
	pair.feed(0x4000380c, [0]*4+[0x49]*32)
	with assets(pair, data), lcd(pair):
		pair.call("draw_text", TEXT, limit=500000)
		require(pair.original.read(X, 2) == 25)
		require(pair.original.cpu.mem_read(GLYPH, 32) == bytes([0x49])*32)
		require(any(e[1] == 0x60020000 for e in pair.original.events))


def verify(pair):
	codecs(pair)
	lines(pair)
	rendered(pair)
