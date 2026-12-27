"""Check drawing state, paint callbacks, transparency and the pending work list."""
from itertools import product
from random import Random
from struct import pack

from display_bus import lcd, PANEL
from display_dirty_test import PENDING, DESKTOP, A, B
from display_events import ROOT, MESSAGE, item, address
from display_images import callbacks
from display_lifecycle_test import TRANS, desktop, child
from display_shapes import DRAW
from display_visible_test import setup, rect, BASE, GUI, ENABLE, CURRENT, LOCAL, OVERLAY
from machine import require

STATE, JOB, NEXT = 0x20004500, 0x20004600, GUI+44


def graphics(pair):
	rng = Random(0x591b8)
	pair.reset()
	for i in range(100):
		pair.write(DRAW-2, rng.randbytes(74))
		pair.call("draw_save", STATE)
		for name in ("pen_size", "gui_draw_mode", "text_mode", "text_align"):
			pair.call(name, rng.getrandbits(8 if name in ("pen_size", "gui_draw_mode") else 32), results=1)
		pair.call("paint_defaults", results=1)
		require(pair.original.read(DRAW+24) == 0x080775d0)
		pair.call("draw_restore", STATE)
		require(pair.original.read(DRAW, 72) == pair.original.read(STATE, 72))


def messages(pair):
	pair.reset()
	setup(pair)
	pair.write(PANEL, 0x9341, 2)
	with lcd(pair):
		for code, key, saved, color in product((0, 1, 13, 14, 15, 20, 23, 34, 40, 100),
				(0, 1, 2), (0, 99), (0x123456, 0x0fffffff)):
			pair.write(0x2000cdb8, saved)
			pair.write(GUI+52, color)
			pair.write(A, pack("<II", 23, key))
			pair.write(MESSAGE, pack("<IhhI", code, 1, 0, A))
			pair.call("desktop_event", MESSAGE)
			if code == 14:
				require(pair.original.read(0x2000cdb8) == (saved or (23 if key == 1 else 0)))
			require(bool(pair.original.events) == (code == 15 and color != 0x0fffffff))


def record(m, msg, *_):
	code = m.read(msg)
	if code != 15:
		return
	h = m.read(msg+4, 2)
	area = m.read(msg+8)
	m.events.append((code, h, area, m.read(area, 8), m.read(DRAW, 72), m.read(OVERLAY, 2)))
	# Subsequent paint messages must reset the drawing mode and local clip.
	m.write(DRAW+12, 4, 1)
	m.write(DRAW+56, B)


def hierarchy(pair, cb, flags, selected, transparent):
	setup(pair, flags, selected)
	pair.write(TRANS, transparent)
	pair.write(LOCAL, 0)
	pair.write(NEXT, 0, 2)
	pair.write(PENDING, 0, 2)
	# Two nested transparent children with a sibling above their parent.
	item(pair, 3, (3, 1, 13, 8), cb, 4, 1, 6, 0, 3)
	item(pair, 4, (2, 2, 6, 4), cb, 5, 2, 7, 5, 3)
	item(pair, 5, (1, 3, 5, 9), cb, 6, 2, flags=3)
	item(pair, 6, (5, 4, 9, 7), cb, 7, 3, flags=3)
	item(pair, 7, (2, 3, 4, 10), cb, 0, 4, flags=3)
	for h in range(1, 8):
		pair.write(address(h)+16, cb)
		pair.write(address(h)+8, rect(BASE))


def overlays(pair):
	pair.reset()
	with callbacks(pair, dict(record=record)) as cb:
		for flags, selected, enabled, transparent in product((0, 1, 2, 3, 0x803, 0x1002, 0x1003),
				(1, 2, 4, 7), (0, 1), (0, 3)):
			hierarchy(pair, cb["record"], flags, selected, transparent)
			pair.write(ENABLE, enabled, 1)
			pair.write(JOB, pack("<h2xII", selected, address(selected), address(selected)+8))
			pair.call("paint_window", JOB)
			pair.call("paint_children", address(selected))
		hierarchy(pair, cb["record"], 3, 1, 3)
		pair.write(ENABLE, 0, 1)
		pair.call("paint_children", address(1))
		require([e[1] for e in pair.original.events] == [2, 4, 7, 5, 3, 6])


def pending(pair):
	pair.reset()
	with callbacks(pair, dict(record=record)) as cb:
		for flags, start, handler, root in product((0, 2, 3, 0x803, 0x1002, 0x2002),
				(0, 1, 2, 3, 6), (0, cb["record"]), (1, 4)):
			hierarchy(pair, cb["record"], flags | 32, 1, 3)
			pair.write(address(2)+16, handler)
			pair.write(address(5)+28, 0x823, 2)
			pair.write(DESKTOP, root, 2)
			pair.write(NEXT, start, 2)
			pair.write(PENDING, 2, 2)
			before = pair.original.read(DRAW, 72)
			for _ in range(3):
				pair.call("paint_pending")
				require(pair.original.read(DRAW, 72) == before)
			require(not pair.original.read(PENDING, 2))
		pair.write(ROOT, 0, 2)
		pair.call("paint_pending")

	# Run the real queue and allocator through the GUI pump.
	pair.reset()
	with callbacks(pair, dict(record=record)) as cb:
		pair.write(ENABLE, 1, 1)
		desktop(pair, cb["record"])
		h = child(pair, 1, 2, cb["record"])
		overlay = child(pair, h, 3, cb["record"])
		pair.write(B, rect((0, 0, 12, 14)))
		pair.call("window_invalidate", 1)
		require(pair.call("gui_pump", results=1, limit=500000))
		require({e[1] for e in pair.original.events} == {1, h, overlay})
		require(pair.original.read(PENDING, 2) == 0)
		require(not pair.call("gui_pump", results=1))


def verify(pair):
	graphics(pair)
	messages(pair)
	overlays(pair)
	pending(pair)
