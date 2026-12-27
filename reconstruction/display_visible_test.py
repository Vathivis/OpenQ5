"""Check covered regions, nested iterations, cursor ordering and pixel coverage."""
from itertools import product
from random import Random
from struct import pack, unpack

from display_bus import lcd, DATA, PANEL
from display_dirty_test import A, B, DESKTOP
from display_events import ROOT, item, address
from display_images import callbacks
from display_shapes import DRAW, CLIP
from machine import require

GUI, REGION, PASS, NESTING, ENABLE, PAINT, OVERLAY = (
	0x2000cbe4, 0x2000cbec, 0x2000cbf4, 0x2000cbf8, 0x2000cbfc, 0x2000cbfd, 0x2000cc0e)
CURRENT, LOCAL = DRAW+60, DRAW+56
BASE, ONE, TWO = (0, 0, 15, 11), (2, 2, 5, 5), (9, 3, 12, 8)


def rect(r):
	return pack("<4h", *r)


def setup(pair, flags=2, selected=1):
	pair.write(ROOT, 1, 2)
	pair.write(DESKTOP, 1, 2)
	pair.write(ENABLE, 1, 1)
	pair.write(CURRENT, selected, 2)
	item(pair, 1, BASE, 0, 2, child=2)
	item(pair, 2, ONE, 0, 3, 1, 4, 3, flags)
	item(pair, 3, TWO, 0, 4, 1)
	item(pair, 4, (3, 3, 6, 6), 0, 5, 2, 0, 5)
	item(pair, 5, (-1, 4, 2, 10), 0, 0, 2)
	for h in range(1, 6):
		pair.write(address(h)+8, rect((3, 2, 12, 7)))
	pair.write(A, rect((1, 1, 14, 8)))
	pair.write(B, rect((0, -2, 8, 10)))


def scan(pair):
	pair.reset()
	rng = Random(0x44640)
	for flags, selected, parent in product((0, 1, 2, 3, 0x23), (0, 1, 2, 4), (0, B)):
		setup(pair, flags)
		for _ in range(9):
			x, y = rng.randrange(-8, 10), rng.randrange(-5, 8)
			bounds = rect((x, y, x+rng.randrange(16), y+rng.randrange(16)))
			for name in ("limit_bottom", "skip_left", "limit_right"):
				pair.write(A, bounds)
				pair.call("visible_"+name, selected, A, parent, results=int(name == "skip_left"))
			pair.call("window_offset", B, A)
	for i, h in product((0, 1, 199, 200, 201, 202, 0xffffffff), (1, 2, 3, 4)):
		setup(pair, 3, h)
		pair.write(GUI, rect(BASE))
		pair.write(REGION, rect((1, 1, 7, 3)))
		pair.write(PASS, i)
		pair.call("visible_region", results=1)


def regions(pair, area):
	active = pair.call("visible_first", area, results=1)
	visible = []
	while active:
		require(len(visible) < 201)
		visible.append(unpack("<4h", pair.original.cpu.mem_read(CLIP, 8)))
		active = pair.call("visible_next", results=1)
	return visible


def pixels(bounds):
	x, y, r, b = bounds
	return set(product(range(x, r+1), range(y, b+1)))


def coverage(pair):
	pair.reset()
	setup(pair)
	visible = regions(pair, 0)
	expected = pixels(BASE) - pixels(ONE) - pixels(TWO)
	seen = set()
	for r in visible:
		require(not seen.intersection(pixels(r)))
		seen.update(pixels(r))
	require(seen == expected)
	pair.write(PANEL, 0x9341, 2)
	pair.write(DRAW, 0xabcd, 2)
	with lcd(pair):
		pair.call("display_clear")
		require(pair.original.events.count(("write", DATA, 2, 0xabcd)) == len(expected))


def cursor(pair):
	def hide(m, r, *_):
		m.events.append(("hide", r, m.read(r, 8)))
		return 1

	def show(m, *_):
		m.events.append(("show",))

	pair.reset()
	with callbacks(pair, dict(hide=hide, show=show)) as cb:
		pair.write(0x2000ce50, cb["hide"])
		pair.write(0x2000ce54, cb["show"])
		for enabled, h, flags, local, overlay, paint in product((0, 1), (1, 2, 4), (0, 2, 3),
				(0, B), (0, 2), (0, 1)):
			setup(pair, flags, h)
			pair.write(LOCAL, local)
			pair.write(OVERLAY, overlay, 2)
			pair.write(ENABLE, enabled, 1)
			pair.write(PAINT, paint, 1)
			pair.call("visible_clip", results=1)
			for area in (0, A):
				regions(pair, area)
				require(pair.original.read(NESTING) == 0)
		setup(pair)
		pair.write(DESKTOP, 3, 2)
		require(not regions(pair, 0))
		setup(pair)
		pair.write(LOCAL, 0)
		pair.write(OVERLAY, 0, 2)
		require(pair.call("visible_first", 0, results=1))
		require(pair.original.events[0][0] == "hide")
		require(pair.call("visible_first", A, results=1))
		require(not pair.original.events)
		require(not pair.call("visible_next", results=1))
		while pair.call("visible_next", results=1):
			require([e[0] for e in pair.original.events] == ["show", "hide"])
		require(pair.original.events == [("show",)])


def verify(pair):
	scan(pair)
	coverage(pair)
	cursor(pair)
