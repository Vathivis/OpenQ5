"""Check parent-relative creation, sibling chains, delete order and default messages."""
from itertools import product
from struct import pack

from display_dirty_test import DESKTOP, PENDING, A
from display_events import ROOT, CAPTURE, MESSAGE, WATCH, WATCHES
from display_images import callbacks
from display_storage_test import obj
from machine import require

WINDOWS, FOCUS = 0x2000cc00, 0x2000cc0c
FLAGS, TRANS = 0x2000cc08, 0x2000cc20


def record(m, msg, *_):
	code = m.read(msg)
	target = m.read(msg+4, 2)
	# Creation and deletion do not define payload bytes.
	extra = (m.read(msg+6, 2), m.read(msg+8)) if code in (14, 38) else ()
	m.events.append((code, target, *extra))


def desktop(pair, cb):
	root = pair.call("window_create", 2, 4, 320, 240, 2, cb, 0, results=1)
	pair.write(DESKTOP, root, 2)
	require(root == 1 and pair.original.read(ROOT, 2) == root)


def child(pair, parent, style, cb=0):
	return pair.call("window_new", 10, 15, 155, 95, parent, style, cb, 8, results=1)


def construction(pair):
	for mode, parent, size in product((0, 1, 2, 3, 8, 10, 32, 34, 64, 66, 0x803, 0xfffe), (0, 1, -1), (0, 44)):
		pair.reset()
		with callbacks(pair, {"receive": record}) as cb:
			desktop(pair, cb["receive"])
			pair.write(FLAGS, mode & 1, 2)
			first = child(pair, 1, 10)
			second = child(pair, 1, 2)
			h = pair.call("window_new", -4, 20, size, size, parent, mode, cb["receive"], 40, results=1)
			require(pair.original.events[-1] == (1, h))
			for i in (0, 1, first, second, h):
				pair.call("window_previous_sibling", i, results=1)
				pair.call("window_to_back", i)
				pair.call("window_notify", i, 2)
			pair.call("window_create", -4, 20, size, size, mode, cb["receive"], 0, results=1)
			for i in (first, second, h):
				pair.call("window_unlink_child", i)
				pair.call("window_unlink_child", i)
				pair.call("window_link_child", i, 0)
				pair.call("window_link_child", i, 1)
	pair.reset()
	require(pair.call("window_new", 0, 0, 1, 1, 0, 0, 0, 6140, results=1) == 0)
	require(pair.call("window_create", 0, 0, 1, 1, 0, 0, 6140, results=1) == 0)


def deletion(pair):
	for mode, first in product((0, 2, 3, 10, 11, 34, 66, 0x803), (0, 2, 3, 4, 5, 6, 99)):
		pair.reset()
		with callbacks(pair, {"receive": record}) as cb:
			callback = cb["receive"]
			desktop(pair, callback)
			for parent in (1, 1, 2, 2, 4):
				child(pair, parent, mode, callback)
			pair.write(WATCH, pack("<Ih2xIh2xIh", WATCH+8, 2, WATCH+16, 5, 0, 6))
			pair.write(WATCHES, WATCH)
			pair.write(CAPTURE, 4, 2)
			pair.write(FOCUS, 6, 2)
			pair.write(0x2000cc10, 5, 2)
			pair.call("window_delete", first)
			if first == 2:
				require(pair.original.events[0] == (38, 1, 2, 7))
				require(pair.original.events[-1] == (11, 2))
				require(pair.original.read(CAPTURE, 2) == pair.original.read(FOCUS, 2) == 0)
			for h in (2, 3, 4, 5, 6):
				pair.call("window_delete", h)
			require(pair.original.read(WINDOWS, 2) == 1)
			require(pair.original.read(TRANS) == 0)
			require(pair.original.read(obj(pair, 1)+24, 2) == 0)
			require(child(pair, 1, 2, callback) == 2)


def markings(pair):
	for mode in (0, 2, 3, 10, 0x803):
		pair.reset()
		with callbacks(pair, {"receive": record}) as cb:
			desktop(pair, cb["receive"])
			h = child(pair, 1, mode)
			for rect in ((5, 6, 5, 6), (0, 0, 120, 25), (100, 40, 100, 200), (7, 7, 4, 4), (0, 0, 319, 239)):
				pair.write(A, pack("<4h", *rect))
				pair.call("window_mark", h, A)
				pair.call("window_mark_all", A)
			require(pair.original.read(PENDING, 2) > 0)
			for message in range(64):
				pair.write(MESSAGE, pack("<IhhI", message, h, 0, A))
				pair.call("window_default", MESSAGE)
				if message == 20:
					require(pair.original.cpu.mem_read(A, 8) == pack("<4h", 0, 0, 154, 94))
				if message == 14:
					require(pair.original.events == [(14, 1, h, A)])


def verify(pair):
	construction(pair)
	deletion(pair)
	markings(pair)
