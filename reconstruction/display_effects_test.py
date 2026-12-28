"""Check the five callbacks of each widget edge style with synthetic bounds and LCD data."""
from itertools import product
from random import Random
from struct import pack, unpack

from display_assets_test import regions
from display_bus import lcd, DATA, PANEL
from display_events import item
from display_leveling import menu_fixture
from display_shapes import DRAW, CLIP, MODE
from display_visible_test import CURRENT, OVERLAY
from machine import require

RECT = 0x20004300
STYLES = ("plain", "border", "bevel")
STROKES = {"draw_foreground": 1, "gui_frame": 4, "gui_hline": 3, "gui_vline": 3}


def windows(pair):
	item(pair, 1, (10, 11, 25, 30), 0)
	item(pair, 2, (20, 21, 29, 28), 0)
	pair.write(CURRENT, 1, 2)
	pair.write(OVERLAY, 0, 2)


def frames(pair):
	pair.reset()
	windows(pair)
	rng = Random(0x71ed4)
	with menu_fixture(pair, STROKES):
		for n in range(90):
			rect = rng.randbytes(8)
			pair.write(RECT, rect)
			pair.write(OVERLAY, 2 if n & 1 else 0, 2)
			for style, direction, explicit in product(STYLES, ("in", "out"), (True, False)):
				name = style+"_"+direction
				if explicit:
					pair.call(name+"_rect", RECT)
				else:
					pair.call(name)
				e = pair.original.events
				if style == "plain":
					require(not e)
				elif style == "border":
					require([t[0] for t in e] == ["draw_foreground", "gui_frame"])
				elif direction == "out":
					require(len(e) == 8 and e[1][0] == "gui_frame")
				else:
					require(len(e) == 13 and e[2][0] == "gui_hline")
			require(pair.original.cpu.mem_read(RECT, 8) == rect)
	for right, bottom, overlay in product((0, 1, 2, 20, 319, 32767), (-1, 0, 1, 2, 239), (0, 2)):
		item(pair, 1, (0, 0, right, bottom), 0)
		pair.write(OVERLAY, overlay, 2)
		for width, style in enumerate(STYLES):
			pair.call(style+"_bounds", RECT)
			w, h = (9, 7) if overlay else (right, bottom)
			require(unpack("<4h", pair.original.cpu.mem_read(RECT, 8)) == (width, width, w-width, h-width))


def panel(pair):
	pair.reset()
	windows(pair)
	pair.write(PANEL, 0x9341, 2)
	pair.write(CLIP, pack("<4h", 0, 0, 11, 10))
	pair.write(RECT, pack("<4h", 1, 0, 9, 8))
	pair.write(DRAW+0x14, 1, 1)
	with lcd(pair), regions(pair, 1):
		for style, direction, explicit, mode in product(STYLES, ("in", "out"), (0, 1), (0, 2, 4)):
			pair.write(MODE, mode, 1)
			pair.write(DRAW+0x30, 0x123456)
			old = pair.original.cpu.mem_read(DRAW, 72)
			name = style+"_"+direction
			if explicit:
				pair.call(name+"_rect", RECT)
			else:
				pair.call(name)
			if style != "bevel":
				require(pair.original.cpu.mem_read(DRAW, 72) == old)
			require(any(t[:2] == ("write", DATA) for t in pair.original.events) == (style != "plain"))


def verify(pair):
	frames(pair)
	panel(pair)
