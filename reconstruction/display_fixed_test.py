"""Check synthetic fixed-width glyphs, composition, spacing and LCD output."""
from itertools import product
from random import Random
from struct import pack

from display_bus import lcd, PANEL
from display_images import callbacks, TARGET, DRIVER, stack
from display_letters import FONT, X
from display_shapes import DRAW, MODE, CLIP
from machine import require

MAP, EXTRA, PAIRS, INFO = 0x20003100, 0x20003200, 0x20003300, 0x20003400
PRIMARY, SECONDARY = 0x20004000, 0x20004500
CODES = (0, 0x40, 0x41, 0x42, 0x44, 0x45, 0x101, 0x102, 0x103, 0x104, 0x105, 0xffff, 0x10000)


def setup(pair):
	pair.reset()
	data = Random(0x7282c).randbytes(256)
	pair.write(PRIMARY, data)
	pair.write(SECONDARY, data[::-1])
	pair.write(DRAW+24, FONT)
	pair.write(DRAW, pack("<2H", 0x2255, 0xabba))
	pair.write(CLIP, pack("<4h", 0, 1, 21, 12))
	pair.write(PANEL, 0x9341, 2)
	pair.write(EXTRA, pack("<2HI", 0x102, 0x104, PAIRS))
	pair.write(PAIRS, pack("<6h", 1, -1, 3, 0, -1, 2))
	pair.write(MAP, pack("<IIIHHBBB", PRIMARY, SECONDARY, EXTRA, 0x41, 0x44, 9, 10, 2))
	pair.write(FONT+20, pack("<BBbbI", 4, 5, 1, 1, MAP))


def metrics(pair):
	setup(pair)
	for extra in (0, EXTRA):
		pair.write(MAP+8, extra)
		for scale in (-2, 0, 1, 3, 127):
			pair.write(FONT+22, scale & 255, 1)
			for code in CODES:
				present = 0x41 <= code <= 0x44 or bool(extra and 0x102 <= code <= 0x104)
				require(pair.call("fixed_has", FONT, code, results=1) == present)
				require(pair.call("fixed_width", code, results=1) == (10*scale & 0xffffffff))
	pair.write(INFO, 0x11223344)
	pair.call("fixed_info", FONT, INFO)
	require(pair.original.read(INFO) == 0x11220002)


def calls(pair):
	def draw(m, *args):
		m.events.append(("glyph", *args, *stack(m, 6), m.read(MODE, 1), m.read(DRAW)))

	def fill(m, *args):
		m.events.append(("fill", *args, m.read(MODE, 1)))

	setup(pair)
	with callbacks(pair, {"draw": draw}) as cb, pair.intercept("draw_fill"):
		pair.write(TARGET, DRIVER)
		pair.write(DRIVER, cb["draw"])
		pair.mock("draw_fill", fill)
		for code, mode, scale, height in product(CODES, (0, 1, 2, 4, 6, 0x102, 0xffff),
				(-1, 1, 2), (1, 4, 5)):
			pair.write(FONT+20, pack("<BBbb", height, 5, scale, 2))
			pair.write(X, pack("<hh", 32761, -2))
			pair.write(DRAW+42, mode, 2)
			pair.write(MODE, 4, 1)
			pair.call("fixed_glyph", code)
			require(pair.original.read(MODE, 1) == 4)
			require(pair.original.read(X, 2) == (32761+10*scale) & 0xffff)
			events = [event for event in pair.original.events if event[0] == "glyph"]
			if code == 0x103:
				require([event[9] for event in events] == [SECONDARY+6*height, SECONDARY])
				require(events[1][-2] == (mode | 2) & 255)
			elif code == 0x104:
				require(not events)


def pixels(pair):
	setup(pair)
	with lcd(pair):
		for x, y, code, mode, scale in product((-3, 5, 21), (0, 3), (0x41, 0x103, 0x104),
				(0, 2, 4, 6), (1, 2)):
			pair.write(X, pack("<hh", x, y))
			pair.write(DRAW+42, mode, 2)
			pair.write(FONT+22, pack("<bb", scale, scale))
			pair.call("fixed_glyph", code)
			if code == 0x104:
				require(not pair.original.events)


def verify(pair):
	metrics(pair)
	calls(pair)
	pixels(pair)
