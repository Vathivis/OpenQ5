"""Check target bounds, ordered spans and pixels, and clipped LCD transactions."""
from itertools import product
from random import Random
from struct import pack

from display_assets_test import regions
from display_bus import lcd, DATA, PANEL
from display_leveling import menu_fixture
from display_shapes import CLIP, DRAW, INK, MODE, samples
from machine import require

PEN, ORIGIN = DRAW+0x14, DRAW+0x40
STROKES = {"draw_hline": 3, "draw_vline": 3, "draw_pixel": 2}


def bounds(*coordinates):
	return int.from_bytes(pack("<4H", *(v & 65535 for v in coordinates)), "little")


def lines(pair):
	rng = Random(0x5fb68)
	for count in (0, 1, 3):
		with regions(pair, count):
			for _ in range(96):
				dx, dy, x, y, end = [rng.randrange(-99999, 99999) for _ in range(5)]
				pair.write(ORIGIN, pack("<2i", dx, dy))
				for name, args, rect in (
					("gui_hline", (y, x, end), (x+dx, y+dy, end+dx, y+dy)),
					("gui_vline", (x, y, end), (x+dx, y+dy, x+dx, end+dy))):
					pair.call(name, *args)
					e = pair.original.events
					require(e[0] == ("first", bounds(*rect)) and e.count(("again",)) == count)
					require(len(e) == 1+count*2)


def shapes(pair):
	pair.write(ORIGIN, pack("<ii", -3, 5))
	for radius in (-5, -2, -1, *range(64), 100, 127):
		pair.call("draw_disc", 8, 29, radius)
		require(pair.original.events[0] == ("draw_hline", (8-radius) & 0xffffffff, 29, (8+radius) & 0xffffffff))
	for count in (0, 1, 2):
		with regions(pair, count):
			for radius in (-4, -1, *range(21), 31, 40):
				pair.call("gui_circle", 12, 14, radius)
				e = pair.original.events
				require(e[0] == ("first", bounds(9-radius, 19-radius, 9+radius, 19+radius)))
				if count:
					require(e[1:5] == [("draw_pixel", (9+radius) & 0xffffffff, 19),
						("draw_pixel", (9-radius) & 0xffffffff, 19), ("draw_pixel", 9, (19+radius) & 0xffffffff),
						("draw_pixel", 9, (19-radius) & 0xffffffff)])
			for width in (*range(18), 33, 64, 127, 254, 255):
				pair.write(PEN, width, 1)
				pair.call("gui_point", 0, 0)
				e = pair.original.events
				require(e[0] == ("first", 0) and e.count(("again",)) == count)
				if count:
					require(e[1][0] == ("draw_pixel" if width == 1 else "draw_hline"))


def panel(pair):
	pair.reset()
	pair.write(ORIGIN, pack("<ii", 2, 1))
	pair.write(INK, 0xd317, 2)
	pair.write(CLIP, pack("<4h", 2, 1, 9, 8))
	with lcd(pair), regions(pair, 1):
		for panel, mode, r, center in product((0x9325, 0x9341), (0, 1), (0, 1, 2, 4), (0, 3, 9)):
			pair.write(PANEL, panel, 2)
			pair.write(MODE, mode, 1)
			pair.write(PEN, 1+2*r, 1)
			for name, args in (("gui_point", (center, center)), ("gui_circle", (center, center, r)),
					("gui_hline", (center, 0, 9)), ("gui_vline", (center, 0, 9))):
				pair.call(name, *args)
				if mode:
					reads = sum(t[:3] == ("read", DATA, 2) for t in pair.original.events)
					require(reads % 2 == 0)
					if reads:
						samples(pair, reads//2)
						pair.call(name, *args)
				if center == 3 and name != "gui_circle":
					require(any(t[:3] == ("write", DATA, 2) for t in pair.original.events))


def verify(pair):
	pair.reset()
	with menu_fixture(pair, STROKES):
		lines(pair)
		shapes(pair)
	panel(pair)
