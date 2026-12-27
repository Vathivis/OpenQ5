"""Check signed rectangles, clipping, transparent overlays and dirty-region merging."""
from itertools import product
from random import Random
from struct import pack

from display_events import ROOT, item, address
from machine import require

A, B, OUT = 0x20004100, 0x20004120, 0x20004140
PENDING, DESKTOP = ROOT-2, ROOT+2


def rect(pair):
	pair.reset()
	rng = Random(0x5902c)
	for i in range(160):
		for r in (A, B):
			pair.write(r, rng.randbytes(8))
		out = (OUT, A, B)[i%3]
		pair.call("rect_intersect", out, A, B, results=1)
		pair.call("rect_union", out, A, B)
		pair.call("rect_limit", A, B)
		pair.call("rect_shift", B, rng.randrange(-70000, 70000), rng.randrange(-70000, 70000))
		pair.call("draw_set_clip", B, results=1)
	pair.call("rect_shift", 0, 1, 2)
	pair.call("rect_union", 0, A, B)
	pair.call("rect_union", OUT, 0, B)
	pair.call("rect_union", OUT, A, 0)


def scene(pair, flags, visible=2, desktop=1):
	pair.write(ROOT, 1, 2)
	pair.write(DESKTOP, desktop, 2)
	pair.write(PENDING, 0, 2)
	item(pair, 1, (0, 0, 319, 239), 0, 2, child=2)
	item(pair, 2, (10, 20, 90, 85), 0, 3, 1, 3, flags=visible)
	item(pair, 3, (20, 25, 100, 95), 0, 4, 2, flags=flags)
	item(pair, 4, (45, 50, 64, 100), 0, 5, 1, flags=2)
	item(pair, 5, (65, 75, 120, 130), 0, 0, 1, flags=3)


def invalidation(pair):
	pair.reset()
	for flags, visible, desktop in product((0, 1, 2, 3, 0x22, 0x23, 0x803, 0xffff), (0, 2), (0, 1, 4)):
		scene(pair, flags, visible, desktop)
		for r in ((0, 0, 2, 3), (10, 15, 55, 70), (0, 80, 90, 90), (50, 60, 49, 90),
				(-320, -240, 319, 239), (32767, 24, 32767, 100)):
			pair.write(A, pack("<4h", *r))
			pair.call("window_invalidate_rect", 3, A)
		pair.call("window_invalidate_rect", 3, 0)
		pair.call("window_invalidate", 3)
	scene(pair, 3)
	pair.call("window_invalidate", 3)
	require(pair.original.read(PENDING, 2) == 3)
	require(pair.original.cpu.mem_read(address(2)+8, 8) == pack("<4h", 20, 25, 90, 85))
	for h in (0, 1, 2, 3, 4, 5):
		pair.call("window_invalidate", h)
		pair.call("window_invalidate_rect", h, A)
		for name in ("window_transparent", "window_opaque"):
			pair.call(name, h)
			pair.call(name, h)
		for mask in (0, 1, 16, 0xffff, 0x10000, 0xffffffff):
			pair.call("widget_set_flags", h, mask)
			pair.call("widget_set_flags", h, mask)
			pair.call("widget_clear_flags", h, mask)


def verify(pair):
	rect(pair)
	invalidation(pair)
