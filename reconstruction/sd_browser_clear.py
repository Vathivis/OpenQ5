"""Check the browser clear against the original LCD transactions and clipping."""
from itertools import product
from struct import pack

from display_bus import lcd, DATA, PANEL, PANELS
from display_visible_test import BASE, ONE, TWO, DRAW, ENABLE, PAINT, LOCAL, B, pixels, setup
from machine import require

OFFSET, MODE = DRAW+64, DRAW+12
BG, FG = 0xabcd, 0x7531


def regions(pair):
	pair.reset()
	setup(pair)
	visible = pixels(BASE) - pixels(ONE) - pixels(TWO)
	areas = (BASE, ONE, (1, 1, 5, 6), (-4, -4, 3, 5), (15, 11, 15, 11), (20, 20, 21, 21))
	with lcd(pair):
		for panel, mode, (dx, dy), bounds in product(PANELS, (0, 1, 3, 4, 5, 0xff), ((0, 0), (3, -2)), areas):
			pair.write(PANEL, panel, 2)
			pair.write(OFFSET, pack("<ii", dx, dy))
			pair.write(DRAW, pack("<HH", BG, FG))
			pair.write(MODE, mode, 1)
			pair.call("clear_area", *bounds)
			m = pair.original
			area = {(x+dx, y+dy) for x, y in pixels(bounds)}
			ink = FG if mode & 4 else BG
			require(m.events.count(("write", DATA, 2, ink)) == len(area & visible))
			require(m.read(MODE, 1) == mode and m.read(DRAW) == BG | (FG << 16))
		for enabled, paint, local, selected in product((0, 1), (0, 1), (0, B), (1, 2, 4)):
			setup(pair, 3, selected)
			pair.write(ENABLE, enabled, 1)
			pair.write(PAINT, paint, 1)
			pair.write(LOCAL, local)
			pair.call("clear_area", -5, -4, 15, 10)


def arguments(pair):
	# A visible-region request uses signed halfwords. The fill keeps the
	# full 32-bit coordinates and repeats them until the iterator ends.
	pair.reset()
	m = pair.original

	def first(cpu, bounds, *_):
		cpu.events.append(("first", cpu.read(bounds, 8), cpu.read(MODE, 1)))
		return 1

	def fill(cpu, *coords):
		cpu.events.append(("fill", *coords, cpu.read(MODE, 1)))

	def again(cpu, *_):
		cpu.events.append(("next",))
		return cpu.events.count(("next",)) < 3

	with pair.intercept("visible_first", "draw_fill", "visible_next"):
		pair.mock("visible_first", first)
		pair.mock("draw_fill", fill)
		pair.mock("visible_next", again)
		for a, b, delta in product((-65537, -32768, 0, 32767, 65537), (-32769, 0, 32768), (-321, 0, 65536)):
			pair.write(OFFSET, pack("<ii", delta, -delta))
			pair.write(MODE, 0x81, 1)
			pair.call("clear_area", a, b, b, a)
			args = tuple(x & 0xffffffff for x in (a+delta, b-delta, b+delta, a-delta))
			region = sum((x & 65535) << (16*i) for i, x in enumerate(args))
			require(m.events == [("first", region, 4)]+[("fill", *args, 4), ("next",)]*3)
			require(m.read(MODE, 1) == 0x81)


def verify(pair):
	regions(pair)
	arguments(pair)
