"""Check nested window motion, anchoring, dirty rectangles and notification order."""
from itertools import product
from random import Random
from struct import pack, unpack

from display_dirty_test import PENDING, DESKTOP
from display_events import ROOT, item, address
from display_images import callbacks
from machine import require

ANCHORS = tuple(n << 7 for n in range(16))
OFFSETS = ((0, 0), (1, 0), (0, -7), (10, -5), (-120, 512), (32767, -32768), (65535, -65535))
# handle, parent, first child, next sibling, bounds
TREE = ((1, 0, 2, 0, (0, 0, 319, 239)), (2, 1, 3, 7, (7, 8, 205, 190)),
	(3, 2, 4, 6, (10, 15, 112, 90)), (4, 3, 5, 0, (15, 17, 107, 86)),
	(5, 4, 0, 0, (20, 25, 50, 39)), (6, 2, 0, 0, (135, 125, 172, 182)),
	(7, 1, 0, 0, (200, 15, 245, 220)))


def windows(pair, token, parent_flags=2, child_flags=2):
	pair.write(ROOT, 1, 2)
	pair.write(DESKTOP, 1, 2)
	pair.write(PENDING, 0, 2)
	flags = (2, parent_flags, child_flags, 0x782, 0x182, child_flags ^ 0x780, 3)
	for handle, parent, child, sibling, rect in TREE:
		ptr = item(pair, handle, rect, token, handle+1 if handle < len(TREE) else 0,
			parent, child, sibling, flags[handle-1])
		pair.write(ptr+8, pack("<4h", rect[0]+1, rect[1]+1, rect[2]-1, rect[3]-1))


def receive(m, message, *_):
	handle = m.read(message+4, 2)
	obj = address(handle)
	m.events.append((m.read(message), handle, m.read(obj, 8), m.read(obj+8, 8), m.read(PENDING, 2)))


def bounds(pair, handle):
	return unpack("<4h", pair.original.cpu.mem_read(address(handle), 8))


def move(pair, token):
	for name, h, (dx, dy), flags in product(("window_shift_siblings", "window_move"), range(8), OFFSETS, (0, 2, 3, 0x22)):
		windows(pair, token, flags)
		pair.call(name, h, dx, dy)
		e = pair.original.events
		require(all(t[0] == 3 for t in e))
		if h == 0:
			require(not e)
		if h == 2:
			require([t[1] for t in e] == ([5, 4, 3, 6, 2, 7] if name == "window_shift_siblings" else [5, 4, 3, 6, 2]))
		if name == "window_shift_siblings" or (h == 2 and not flags & 2):
			require(pair.original.read(PENDING, 2) == 0)


def resize(pair, token):
	for parent, child, (dw, dh) in product(ANCHORS, ANCHORS, OFFSETS[:4]):
		windows(pair, token, parent | 2, child | 2)
		pair.call("window_resize", 2, dw, dh)
		e = pair.original.events
		if not (dw or dh):
			require(not e)
			continue
		require(e[-1][:2] == (5, 2))
		l, t, r, b = bounds(pair, 2)
		require((r-l, b-t) == (198+dw, 182+dh))
		require(l == 7-(dw if parent & 0x280 == 0x80 else 0))
		require(t == 8-(dh if parent & 0x500 == 0x100 else 0))
		x, y, right, bottom = bounds(pair, 3)
		require(right-x == 102+(dw if child & 0x280 == 0x280 else 0))
		require(bottom-y == 75+(dh if child & 0x500 == 0x500 else 0))
	for handle, (x, y) in product((0, 2, 5), OFFSETS):
		windows(pair, token, 0, 3)
		pair.call("window_resize", handle, x, y)


def arrange(pair, token):
	rng = Random(0x5ef38)
	for anchor, delta in product(ANCHORS, ((0, 0, 0, 0), (5, 7, 5, 7), (1, -3, 7, -9), (-100, 10, 5, 155))):
		windows(pair, token, 2, anchor | 2)
		pair.call("window_arrange", address(2), *delta)
		left, top, right, bottom = delta
		require(bounds(pair, 3) == (10+(right if anchor & 0x280 == 0x80 else left),
			15+(bottom if anchor & 0x500 == 0x100 else top), 112+(right if anchor & 0x80 else left),
			90+(bottom if anchor & 0x100 else top)))
	for i in range(180):
		windows(pair, token, rng.choice(ANCHORS) | rng.randrange(4), rng.choice(ANCHORS) | rng.randrange(4))
		delta = [rng.randrange(-70000, 70000) for _ in range(4)]
		pair.call("window_arrange", address(rng.randrange(1, 8)), *delta)


def verify(pair):
	pair.reset()
	with callbacks(pair, {"receive": receive}) as methods:
		move(pair, methods["receive"])
		resize(pair, methods["receive"])
		arrange(pair, methods["receive"])
