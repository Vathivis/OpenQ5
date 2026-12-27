"""Check every label selector, every stack page, name wrapping and title fallback."""
from itertools import product
from random import Random
from struct import pack

from display_confirm import write_nv
from display_leveling import MENU, UI, MENU_SERVICES, menu_fixture, release
from machine import require

FILE, OUT = 0x20002268, 0x20003500
CATALOG, TEXT = 0x2000aa4c, 0x20004000
SEGMENT, TITLE = MENU+0x38, MENU+0x58


def catalog(pair):
	for language in range(256):
		pair.write(CATALOG, b"\xe7"*1000)
		pair.write(UI+0x84, language, 1)
		pair.call("language_labels")
		count = sum(pair.original.read(CATALOG+4*i) != 0xe7e7e7e7 for i in range(250))
		require(count == (211 if language in (1, 2, 3) else 202 if language in (6, 7, 10, 12) else 50))
	# Keep language changes connected to the simulated nonvolatile write and button redraw.
	with menu_fixture(pair, {**MENU_SERVICES, "nv_write": 3}):
		pair.mock("nv_write", write_nv)
		pair.write(UI+0x1ed, 1, 1)
		for index in range(8):
			pair.write(0x2000bf78+24*index, 2+index, 2)
		for h in (3, 5, 6, 7, 8, 9, 0, 4):
			release(pair, "menu_16_event", h)
			require(pair.original.events[0][0] == "write_nv")
			require(sum(e[0] == "set_label" for e in pair.original.events) == 7)


def names(pair):
	for path, width in product((b"", b"plain", b"0:/", b"0:/a.b/c", b"0:/.meta",
			b"abc.def.ghi", b"x/abc.", b"0123456789abcdef", b"/path/0123456789abcdef.gcode",
			b"sample/12345678901234.g", b"0123456789abcdefghijklmnop",
			b"0123456789abcdefghijklmnop.gco", b"xy/\xf0\x9f\x8c\x9a.g"), (-1, 0, 3, 4, 5, 8, 10, 16)):
		pair.write(FILE, path+b"\0")
		for split in (max(0, width-8), max(1, width-1), width, width+1):
			pair.write(OUT, bytes(32))
			pair.call("display_file_name", FILE, width, split, OUT)
	for src, dest in ((FILE, 0), (0, OUT), (0, 0)):
		pair.call("display_file_name", src, 16, 8, dest)
	pair.write(FILE, b"0:/alpha/example.gcode\0")
	pair.write(OUT, bytes(32))
	pair.call("display_file_name", FILE, 16, 4, OUT)
	require(pair.original.string(OUT) == b"exam\nple.g")


def labels(pair):
	# Synthetic strings in paired SRAM replace every stock label token.
	for i in range(251):
		pair.write(CATALOG+4*i, TEXT+32*i)
		pair.write(TEXT+32*i, f"L{i}".encode()+b"\0")


def titles(pair):
	labels(pair)
	pair.write(FILE, b"0:/sub/print.gcode\0")
	for current in (1, 3, 5, 6, 7):
		for page in range(256):
			pair.write(MENU, bytes((1, page, current)))
			pair.write(MENU+0x32, 2, 1)
			require(pair.call("menu_segment", 1, results=1) == SEGMENT)
			if page < 35 or page in (127, 128, 255):
				require(pair.call("menu_title", results=1) == TITLE)
	for depth in (0, 1, 2, 8, 24, 49, 128, 255):
		pair.write(MENU, b"\x01"*50)
		pair.write(MENU+0x32, depth, 1)
		pair.call("menu_title", results=1)
	for n in (0, 1, 2, 25, 26, 27, 28, 29):
		pair.write(MENU, bytes((1, 2)))
		pair.write(MENU+0x32, 1, 1)
		pair.write(pair.original.read(0x2000ab24), b"a"*n+b"\0")
		pair.write(pair.original.read(0x2000ad54), b"b\0")
		pair.call("menu_title", results=1)
		expected = b"a"*n+(b">...>" if n+2 >= 29 else b">")+b"b" if n else b"b"
		require(pair.original.string(TITLE) == expected)
	labels(pair)
	for path in (b"example.gcode", b"0:/directory/abcdefghijklmnop.g", b"/x.y/plain"):
		pair.write(FILE, path+b"\0")
		for pages in ((3,), (1, 3, 5), (1, 6, 9), (0, 1, 1, 1, 1, 1, 1, 1, 3), (9, 5, 9)):
			pair.write(MENU, bytes(pages))
			pair.write(MENU+0x32, len(pages)-1, 1)
			pair.call("menu_title", results=1)


def defaults(pair):
	for value, state in product((0, 0x1234, 0x800000, 0xffffffff), (0, 1, 2, 3, 255, 0xffffffff)):
		pair.call("button_default_font", value)
		pair.call("button_default_background", value, state)
		pair.call("button_default_foreground", value, state)
		pair.call("widget_default_effect", value, results=1)
		pair.call("widget_init", OUT, value, state)
	with pair.intercept("text_background"):
		pair.mock("text_background", lambda m, c, *_: m.events.append(("background", c)))
		for mode in (0, 1, 2, 255):
			pair.write(UI+0x92, mode, 1)
			pair.write(0x200028ac, OUT)
			pair.call("menu_defaults")
			require(pair.original.read(0x2000cc90, 42) == 0)
			require(pair.original.read(0x200028ac) == (OUT if mode == 1 else 0x08079ba4))


def verify(pair):
	pair.reset(Random(0x2d870).randbytes(65536))
	catalog(pair)
	names(pair)
	titles(pair)
	defaults(pair)
