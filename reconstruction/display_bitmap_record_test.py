"""Check the bitmap handle, three table callbacks and their connection to the LCD."""
from itertools import product
from struct import pack

from display_assets_test import IMAGE, METHODS, PIXELS, regions
from display_bus import lcd, DATA, PANEL
from display_images import callbacks
from display_leveling import menu_fixture
from display_shapes import DRAW, CLIP
from display_storage_test import obj
from machine import FLASH, require

RECORD = 0x20004600


def dimensions(pair):
	pair.reset()
	pair.write(RECORD, pack("<IIhh", FLASH+0x59cd8, IMAGE, 0, 0))
	for width, height in product((0, 1, 2, 255, 320, 32767, 32768, 65535), (0, 1, 240, 32768, 65535)):
		pair.write(IMAGE, pack("<HH", width, height))
		require(pair.call("bitmap_width", RECORD, results=1) == width)
		require(pair.call("bitmap_height", RECORD, results=1) == height)


def custom(m, ptr, x, y, _):
	m.events.append(("custom", ptr, x, y, m.read(ptr+4)))


def positions(pair):
	pair.reset()
	handle = pair.call("gui_bitmap", IMAGE, -1, 2, results=1)
	ptr = obj(pair, handle)
	require(pair.original.read(ptr) == FLASH+0x59cd8)
	with callbacks(pair, {"custom": custom}) as cb, menu_fixture(pair, {"gui_image": 3}):
		for dx, dy, x, y in product((-32768, -1, 0, 12, 32767), (-32768, 0, 15, 32767),
				(-0x80000000, -1, 25, 0x7fffffff), (-23, 45, 0x7fffffff)):
			pair.write(ptr+8, pack("<hh", dx, dy))
			expect = [("gui_image", IMAGE, (x+dx) & 0xffffffff, (y+dy) & 0xffffffff)]
			pair.call("bitmap_draw", ptr, x, y)
			require(pair.original.events == expect)
			for table, method in ((FLASH+0x59cd8, 0), (METHODS, FLASH+0x59c91), (METHODS, cb["custom"])):
				pair.write(ptr, table)
				pair.write(METHODS, method)
				pair.call("bitmap_paint", handle, x, y)
				if method == cb["custom"]:
					require(pair.original.events == [("custom", ptr, x & 0xffffffff, y & 0xffffffff, IMAGE)])
				else:
					require(pair.original.events == expect)
		pair.call("bitmap_paint", 0, 1, 2)
		require(not pair.original.events)


def connected(pair):
	pair.reset()
	pair.write(PANEL, 0x9341, 2)
	pair.write(DRAW+64, pack("<ii", 2, 3))
	pair.write(CLIP, pack("<4h", 0, 0, 11, 12))
	pair.write(PIXELS, pack("<12H", *(i*0x801+1 for i in range(12))))
	with lcd(pair), regions(pair, 1):
		for table, layer, dx, dy in product((0, FLASH+0x73134), (0, 1), (-1, 2, 15), (-2, 1, 25)):
			pair.write(IMAGE, pack("<4H3I", 4, 3, 8, 16, PIXELS, 0, table))
			pair.write(DRAW+13, layer, 1)
			h = pair.call("gui_bitmap", IMAGE, dx, dy, results=1)
			pair.call("bitmap_paint", h, 0, 0)
			require(any(t[:2] == ("write", DATA) for t in pair.original.events) == (dx < 15 and dy < 25))
			pair.call("gui_free", h)


def verify(pair):
	dimensions(pair)
	positions(pair)
	connected(pair)
