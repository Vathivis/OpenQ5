"""Check RGB565 callback selection, clipping, color changes and output at the LCD."""
from itertools import product
from struct import pack

from display_assets_test import IMAGE, METHODS, PIXELS, PALETTE, regions
from display_bus import lcd, DATA, PANEL
from display_images import TARGET
from display_leveling import menu_fixture
from display_shapes import DRAW, INK, CLIP, MODE
from machine import FLASH, require

LAYER, FOREGROUND = DRAW+13, DRAW+48
DIRECT = FLASH+0x73134
VALUES = (0x1234, 0x1234, 0x03e0, 0x1f, 0x1f, 0, 0xffff, 0x1234, 0x8430, 0x8430, 0xf800, 0x1f)
SCALES = ((0, 1), (1, 0), (1, 1), (0, 0), (1, 2), (3, 1), (3, 2), (-1, 1), (1, -2))
CALLS = {"draw_bitmap": 10, "display_put": 3, "draw_fill": 4}


def start(pair):
	pair.reset()
	pair.write(TARGET, 0)
	pair.write(PIXELS, pack("<12H", *VALUES))
	pair.write(PANEL, 0x9341, 2)


def state(pair, mode, layer, clip):
	pair.write(DRAW, pack("<HH", 0xaced, 0x1234))
	pair.write(FOREGROUND, 0xabcdef)
	pair.write(MODE, bytes((mode, layer)))
	pair.write(CLIP, pack("<4h", *clip))


def rectangles(pair):
	for layer in (*range(256), 256, 65535, 0xffffffff):
		require(pair.call("layer_format", layer, results=1) == (0 if layer else 565))
		require(pair.call("layer_native", layer, results=1) == (layer == 0))
	clips = ((0, 0, 9, 8), (2, 1, 3, 2), (1, 2, 1, 2), (4, 4, 1, 1))
	with menu_fixture(pair, CALLS):
		for (x, y), (sx, sy), layer, mode, clip in product(((-3, -2), (0, 0), (1, 2), (4, 1), (20, 20)),
				SCALES, (0, 1, 255), (0, 2, 4, 7), clips):
			state(pair, mode, layer, clip)
			pair.call("draw_rgb565", x, y, 4, 3, PIXELS, 0x12345678, sx, sy)
			e = pair.original.events
			if sx | sy == 1 and not layer:
				require(e == [("draw_bitmap", x & 0xffffffff, y & 0xffffffff, 4, 3, 1, 1, 16, 8, PIXELS, 0)])
				require(pair.original.read(FOREGROUND) == 0xabcdef)
			elif sx | sy == 1:
				expected = [(i, j) for j in range(y, y+3) for i in range(x, x+4)
					if clip[0] <= i <= clip[2] and clip[1] <= j <= clip[3]]
				require([t[1:3] for t in e] == expected)
				require(pair.original.read(FOREGROUND) == (0x0fffffff if expected else 0xabcdef))
			else:
				require(pair.original.read(FOREGROUND) == 0x0fffffff)
		for width, height, layer, (sx, sy) in product((-1, 0, 1), (-1, 0, 2), (0, 1), SCALES):
			state(pair, 0, layer, clips[0])
			pair.call("draw_rgb565", 1, 2, width, height, PIXELS, 0, sx, sy)
		state(pair, 0, 1, clips[0])
		pair.call("draw_rgb565", 0, 0, 4, 3, PIXELS, 0, 1, 1)
		require([t[-1] for t in pair.original.events] == list(VALUES))
		require(pair.original.read(INK, 2) == 0x1234)


def images(pair):
	pair.write(METHODS, FLASH+0x72665)
	pair.write(DRAW+64, pack("<ii", 3, -3))
	pair.write(PALETTE, pack("<III", 0, 1, 0))
	with lcd(pair), regions(pair, 1):
		for table, layer, mode, palette in product((METHODS, DIRECT), (0, 1), (0, 2, 4, 7), (0, PALETTE)):
			state(pair, mode, layer, (0, 0, 5, 6))
			pair.write(IMAGE, pack("<4H3I", 4, 3, 8, 16, PIXELS, palette, table))
			pair.call("gui_image", IMAGE, -4, 5)
			require(any(t[:2] == ("write", DATA) for t in pair.original.events))
			require(pair.original.read(MODE, 1) == mode)
		for sx, sy in ((1, 1), (1, 2), (3, 1), (3, 2)):
			state(pair, 0, 0, (0, 0, 8, 6))
			pair.call("draw_rgb565", -1, 2, 4, 3, PIXELS, 0, sx, sy)
			require(any(t[:2] == ("write", DATA) for t in pair.original.events))


def verify(pair):
	start(pair)
	rectangles(pair)
	images(pair)
