"""Check clipping, inversion, color changes and all LCD writes."""
from itertools import product
from random import Random
from struct import pack

from display_bus import lcd, DATA, PANEL, PANELS
from machine import require

DRAW, INK, CLIP, MODE = 0x2000cb14, 0x2000cb16, 0x2000cb18, 0x2000cb20


def samples(pair, count):
	pair.feed(DATA, [value for i in range(count) for value in (0x1234, (i*977+0x9acd) & 65535)])


def colors(pair, rng):
	for name in ("color_mask", "display_mask"):
		require(pair.call(name, results=1) == 65535)
	for rgb in [0, 0xff, 0xff00, 0xff0000, 0xffffff, 0xffffffff] + [rng.getrandbits(32) for _ in range(96)]:
		for prefix in ("color", "display", "draw"):
			pixel = pair.call(prefix+"_pack", rgb, results=1)
			expanded = pair.call(prefix+"_expand", pixel, results=1)
			require(pair.call(prefix+"_pack", expanded, results=1) == pixel)
	for old, mode in product(range(8), (0, 1, 2, 4, 5, 6, 7, 255)):
		pair.write(MODE, old, 1)
		require(pair.call("draw_mode", mode, results=1) == old)
		for name in ("draw_background", "draw_foreground"):
			value = rng.getrandbits(32)
			pair.call(name, value)
			pair.write(DRAW-2, rng.randbytes(6))
			pair.call(name, value)


def shapes(pair):
	pair.call("display_bounds", 0x20004002)
	pair.call("draw_reset_clip")
	require(pair.original.read(CLIP, 8) == (319 << 32 | 239 << 48))
	for panel in PANELS:
		pair.write(PANEL, panel, 2)
		for x, y in ((0, 0), (319, 239), (321, 240), (-1, 5), (65539, 65540)):
			pair.call("display_put", x, y, 0x12ab57)
			samples(pair, 1)
			pair.call("display_get", x, y, results=1)
			samples(pair, 1)
			pair.call("display_invert", x, y)
		for mode in (0, 1, 6, 7):
			pair.write(MODE, mode, 1)
			pair.write(INK, 0x7ac5, 2)
			for start, end in ((1, 0), (0, 0), (-1, 4), (237, 241)):
				for name, x, y in (("display_hline", start, 8), ("display_vline", 8, start)):
					samples(pair, (mode & 1)*max(0, end-start+1))
					pair.call(name, x, y, end)
				pair.call("display_fill", start, start, end, end)
			for left, top, right, bottom in ((2, 3, 5, 6), (-3, -2, 0, 1), (6, 5, 4, 3)):
				pair.write(CLIP, pack("<4h", left, top, right, bottom))
				for x, y, x1, y1 in ((-9, -9, 9, 9), (0, 0, 0, 0), (2, 3, 5, 6),
						(5, 6, 3, 4), (1, 4, 7, 10), (4, 2, 5, 8), (9, 10, 11, 12)):
					x_ok, y_ok = left <= x <= right, top <= y <= bottom
					samples(pair, (mode & 1) * (x_ok and y_ok))
					pair.call("draw_pixel", x, y)
					samples(pair, (mode & 1) * y_ok * max(0, min(right, x1)-max(left, x)+1))
					pair.call("draw_hline", x, y, x1)
					samples(pair, (mode & 1) * x_ok * max(0, min(bottom, y1)-max(top, y)+1))
					pair.call("draw_vline", x, y, y1)
					pair.call("draw_fill", x, y, x1, y1)


def verify(pair):
	rng = Random(0x5e69c)
	pair.reset(rng.randbytes(65536))
	colors(pair, rng)
	with lcd(pair):
		shapes(pair)
