"""Check packed cursor indices, saved backgrounds, clipping and motion in all directions."""
from itertools import product
from random import Random
from struct import pack, unpack

from display_bus import lcd, DATA, PANEL
from display_events import PENDING, ROOT, item, event
from display_images import callbacks
from display_shapes import samples
from machine import FLASH, require

CURSOR, DRIVER = 0x2000ccbc, 0x200028a4
SHAPE, IMAGE, PALETTE, TABLE = 0x20004200, 0x20004300, 0x20004400, 0x20004500
PIXELS, COLORS, SAVED = 0x20005001, 0x20005800, 0x20007400
PANEL_TABLE = FLASH+0x72ec0
FULL = (0, 0, 319, 239)


def pixels(pair):
	rng = Random(0x71bf4)
	for depth, padding in product((0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 12, 15, 16, 17, 255), (0, 1, 5)):
		valid = depth in (1, 2, 4, 8, 16)
		stride = (17*depth+7)//8+padding if valid else 8
		pair.write(IMAGE, pack("<4HI", 17, 3, stride, depth, PIXELS if valid else 0))
		rows = rng.randbytes(3*stride)
		pair.write(PIXELS, rows)
		for y, x in product(range(3), range(17)):
			row = rows[y*stride:(y+1)*stride]
			if depth == 16:
				index = int.from_bytes(row[2*x:2*x+2], "little")
			elif valid:
				index = int.from_bytes(row, "big") >> (stride*8-(x+1)*depth) & ((1 << depth)-1)
			else:
				index = 0
			require(pair.call("image_pixel", IMAGE, x, y, results=1) == index)


def pixel(m, x, y, color, _):
	m.events.append(("put", x, y, color))


def background(m, x, y, *_):
	m.events.append(("get", x, y))
	return (x+y*320+0x1234) & 65535


def init(pair, clip=FULL, width=4, height=3, depth=8):
	item(pair, 4, (0, 0, 0, 0), 0)
	pair.write(SHAPE, pack("<Iii", IMAGE, 1, 2))
	pair.write(IMAGE, pack("<4HII", width, height, 4, depth, PIXELS, PALETTE))
	pair.write(PALETTE, pack("<III", 16, 1, COLORS))
	pair.write(COLORS, pack("<16I", *(i*0x050a11 for i in range(16))))
	pair.write(PIXELS, bytes((0, 1, 4, 2, 5, 3, 0, 2, 15, 0, 1, 7)))
	pair.write(CURSOR, pack("<8hBB2xh2xIii4H", 8, 7, 7+width, 6+height, *clip, 9, 1, 4, SHAPE, 9, 9,
		0, 0xa123, 0xb456, 0xc789))
	pair.write(SAVED, pack("<12H", *range(0xd000, 0xd00c)))


def inactive(pair):
	for handle, visible, shape, coords in product((0, 4), (0, 1), (0, SHAPE), ((9, 9), (8, 9), (9, 12), (-257, 48000))):
		if not shape and handle and visible and coords != (9, 9):
			continue
		init(pair, width=0, height=0)
		pair.write(CURSOR+17, visible, 1)
		pair.write(CURSOR+20, handle, 2)
		pair.write(CURSOR+24, shape)
		pair.call("cursor_move", *coords)
		current = unpack("<ii", pair.original.cpu.mem_read(CURSOR+28, 8))
		require(current == (coords if handle else (9, 9)))
		require(not pair.original.events)


def motions(pair):
	with callbacks(pair, {"put": pixel}) as methods, pair.intercept("display_get"):
		pair.mock("display_get", background)
		pair.write(DRIVER, TABLE)
		pair.write(TABLE+0x24, methods["put"])
		for clip in (FULL, (9, 8, 10, 8), (0, 0, 0, 0), (12, 9, 11, 8)):
			for dx, dy in product(range(-5, 6), range(-4, 5)):
				init(pair, clip)
				pair.call("cursor_move", 9+dx, 9+dy)
				m = pair.original
				require(unpack("<4h", m.cpu.mem_read(CURSOR, 8)) == (8+dx, 7+dy, 11+dx, 9+dy))
				saved = unpack("<12H", m.cpu.mem_read(SAVED, 24))
				for j, i in product(range(3), range(4)):
					x, y = dx+i, dy+j
					if 0 <= x < 4 and 0 <= y < 3:
						expect = 0xd000 + y*4+x
					elif clip[0] <= 8+x <= clip[2] and clip[1] <= 7+y <= clip[3]:
						expect = 8+x+(7+y)*320+0x1234
					else:
						expect = 0
					require(saved[j*4+i] == expect, dx, dy, saved, expect)
				for op, x, y, *_ in m.events:
					require(clip[0] <= x <= clip[2] and clip[1] <= y <= clip[3])
		for width, height, depth, dx, dy in product((0, 1, 2), (0, 1, 3), (1, 2, 4, 8, 16), (-1, 1), (-1, 1)):
			init(pair, FULL, width, height, depth)
			if depth == 16:
				pair.write(PIXELS, pack("<6H", 1, 0, 15, 4, 5, 2))
			pair.call("cursor_move", 9+dx, 9+dy)


def dispatch(pair):
	pair.reset()
	with callbacks(pair, {"event": event}) as handlers, lcd(pair):
		pair.write(ROOT, 1, 2)
		item(pair, 1, FULL, handlers["event"])
		for panel, table in product((0x9325, 0x9341), (PANEL_TABLE, TABLE)):
			pair.write(PANEL, panel, 2)
			pair.write(DRIVER, table)
			pair.write(TABLE+0x24, FLASH+0x5e69d)
			init(pair)
			for x, y, down in ((10, 9, 1), (10, 11, 1), (8, 8, 1), (3, 4, 0), (0, 0, 0)):
				pair.write(PENDING, pack("<iiB3x", x, y, down))
				pair.call("pointer_dispatch", results=1)
				require(any(t[:2] == ("write", DATA) for t in pair.original.events))
				if down:
					require(any(t[:2] == ("message", 12) for t in pair.original.events))
			init(pair)
			samples(pair, 12)
			pair.call("cursor_move", 50, 50)
			require(sum(t[:2] == ("read", DATA) for t in pair.original.events) == 24)


def verify(pair):
	pair.reset()
	pixels(pair)
	inactive(pair)
	motions(pair)
	dispatch(pair)
