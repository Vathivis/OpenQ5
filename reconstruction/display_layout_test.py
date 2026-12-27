"""Compare the widget text box, local coordinates, line separators and clipping."""
from itertools import product
from random import Random
from struct import pack

from display_bus import lcd
from display_dirty_test import A, B, OUT
from display_encoding_test import screen
from display_events import address
from display_fixed_test import setup as fixed_font
from display_letters import text_fixture, FONT, TEXT, CURSOR, OPS
from display_shapes import DRAW
from display_visible_test import setup, rect, LOCAL, OVERLAY, ENABLE, CURRENT
from machine import FLASH, require


def helpers(pair):
	pair.reset()
	setup(pair)
	rng = Random(0x59a64)
	for i in range(160):
		pair.write(A, rng.randbytes(8))
		pair.call("rect_inset", A if i & 1 else B, A, rng.getrandbits(32))
		pair.call("client_bounds", A, A if i & 1 else B)
	for current, overlay in product(range(6), (0, 1, 4)):
		pair.write(CURRENT, current, 2)
		pair.write(OVERLAY, overlay, 2)
		for dest in (OUT, 0):
			pair.call("window_client_rect", dest)
			pair.call("gui_client_rect", dest)
		pair.call("window_is_transparent", current, results=1)
		if current:
			pair.call("client_bounds", address(current), OUT)
			for local in (0, A, B, 0):
				pair.call("gui_clip", local, results=1)
	for value in range(256):
		pair.write(TEXT, value, 1)
		pair.write(CURSOR, TEXT)
		require(pair.call("text_line_end", CURSOR, results=1) == (value == 0))
		require(pair.original.read(CURSOR) == TEXT+(value == 10))


def layout(pair):
	pair.reset()
	setup(pair, 3)
	pair.write(ENABLE, 0, 1)
	pair.write(A, rect((-1, 1, 10, 20)))
	pair.write(B, rect((3, -5, 11, 12)))
	with text_fixture(pair) as (_, passes):
		for align, area, previous, line, data in product(range(16), (0, A), (0, B), (0, OPS),
				(b"", b"AB\nC", b"\nA\n", b"a\x82b", b"AA\rBB", b"longer")):
			pair.write(TEXT, data+bytes(16))
			pair.write(LOCAL, previous)
			pair.write(FONT+16, line)
			pair.write(OVERLAY, 2 if align & 1 else 0, 2)
			passes[0] = 2 if align & 4 else 1
			pair.call("text_rect", TEXT, area, align)
			require(pair.original.read(LOCAL) == (previous if area else 0))
		pair.call("text_rect", 0, A, 3)


def rendered(pair):
	fixed_font(pair)
	screen(pair)
	pair.write(ENABLE, 1, 1)
	pair.write(0x2000cc06, 1, 2)
	pair.write(FONT, pack("<II", FLASH+0x7282d, FLASH+0x7295f))
	pair.call("text_encoding_default")
	pair.write(A, rect((1, 1, 29, 21)))
	pair.write(B, rect((7, 4, 26, 19)))
	pair.write(TEXT, b"AB\nC\xc4\x83\x00")
	with lcd(pair):
		for align in range(16):
			pair.write(LOCAL, B)
			pair.call("text_rect", TEXT, A, align, limit=500000)
			require(pair.original.read(LOCAL) == B)


def verify(pair):
	helpers(pair)
	layout(pair)
	rendered(pair)
