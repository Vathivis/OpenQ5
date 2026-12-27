"""Check nested windows, capture, input suppression and callback data."""
from contextlib import contextmanager
from itertools import product
from struct import pack

from display_images import callbacks
from display_mapping import PENDING, CAL, SENT
from display_samples import TICKS, LAST, point
from machine import require

ROOT, CAPTURE, WATCHES = 0x2000cc04, 0x2000cc0a, 0x2000cc14
MODAL, PRESSED, PREVIOUS = 0x2000cdc0, 0x2000cdc8, 0x2000ce14
MESSAGE, WATCH = 0x20004300, 0x20004400


def address(handle):
	return 0x20007000 + handle*0x100


def item(pair, handle, bounds, callback, following=0, parent=0, child=0, sibling=0, flags=2):
	dest = address(handle)
	pair.write(0x200068cc+handle*6, dest-0x20006d5c, 2)
	pair.write(dest, pack("<4h8xI4hH", *bounds, callback, following, parent, child, sibling, flags))
	return dest


def event(m, msg, *_):
	code = m.read(msg)
	target = m.read(msg+4, 2)
	args = []
	if code in (12, 13, 17):
		point = m.read(msg+8)
		if code == 13:
			args.extend((m.read(msg+6, 2), m.read(point)))
			point = m.read(point+8)
		args.append(m.read(point, 10 if code == 17 else 9) if point else None)
	m.events.append(("message", code, target, *args))


def cursor(m, x, y, *_):
	m.events.append(("cursor", x, y))


@contextmanager
def tree(pair, callback=event):
	with callbacks(pair, {"receive": callback}) as cb, pair.intercept("cursor_move", "window_default"):
		pair.mock("cursor_move", cursor)
		pair.mock("window_default", event)
		pair.write(ROOT, 1, 2)
		item(pair, 1, (0, 0, 319, 239), cb["receive"], 2, child=2)
		item(pair, 2, (10, 20, 45, 80), cb["receive"], 3, 1, 4, 3)
		item(pair, 3, (40, 35, 100, 90), cb["receive"], 4, 1)
		item(pair, 4, (15, 25, 30, 45), cb["receive"], 0, 2)
		yield cb["receive"]


def handles(pair):
	for h in range(6):
		pair.call("gui_object", h, results=1)
		pair.call("window_parent", h, results=1)
		pair.call("window_first_sibling", h, results=1)
		pair.call("window_listed", h, results=1)
		pair.call("window_valid", h, results=1)
		for parent in range(6):
			pair.call("window_descendant", h, parent, results=1)
	for index in range(10):
		pair.call("window_watch", WATCH+8*index)
	for index in (10, 9, 0, 3, 8, 5, 6, 7, 4, 1, 2):
		pair.call("window_unwatch", WATCH+8*index)
	require(pair.original.read(WATCHES) == 0)
	for flags, x, y in product((0, 2, 18), (-1, 0, 10, 15, 30, 40, 45, 46, 319, 320), (0, 20, 26, 35, 45, 81, 239, 240)):
		pair.write(address(3)+28, flags, 2)
		pair.call("window_at", x, y, results=1)
		for stop in (0, 2, 3, 4):
			pair.call("window_find", 1, stop, x, y, results=1)
	pair.write(address(3)+28, 2, 2)


def messages(pair, receiver):
	for callback, flag in product((0, receiver), (2, 18)):
		pair.write(address(2)+16, callback)
		pair.write(address(2)+28, flag, 2)
		pair.call("window_enabled", 2, results=1)
		for h in (0, 1, 2, 4):
			pair.write(MESSAGE, pack("<IhhI", 0x26, 17, 7, 2))
			pair.call("window_send", h, MESSAGE)
			pair.call("window_signal", h, 0x26)
			pair.call("window_send_parent", h, MESSAGE)
			pair.call("window_send_parent", h, 0)
			pair.write(CAPTURE, h, 2)
			pair.call("window_release")
			if h:
				pair.call("window_deliver", h, MESSAGE)
				pair.call("window_input", h, MESSAGE)
	pair.write(address(2)+28, 2, 2)


def dispatch(pair):
	for capture, modal, auto, disabled in product((0, 2, 3), (0, 1, 2, 4), (0, 1), (0, 16)):
		pair.write(PREVIOUS, bytes(12))
		pair.write(PRESSED, 0, 2)
		pair.write(CAPTURE, capture, 2)
		pair.write(MODAL, modal, 2)
		pair.write(0x2000ce8a, auto, 1)
		pair.write(address(4)+28, disabled | 2, 2)
		for x, y, down in ((0, 0, 0), (12, 24, 0), (18, 30, 1), (18, 30, 1), (20, 31, 1),
				(43, 42, 1), (12, 32, 0), (47, 42, 1), (500, 60, 0), (500, 61, 1), (500, 62, 0)):
			pair.write(PENDING, pack("<iiB3s", x, y, down, b"abc"))
			pair.call("pointer_dispatch", results=1)
			require(not pair.original.read(WATCHES))


def stroke(pair):
	# A physical sample pair becomes a nested notification after two polls.
	pair.reset()
	with tree(pair):
		pair.call("touch_calibrate", 100, 3290, 100, 2490)
		pair.write(CAL+40, b"\xff"*8)
		pair.write(SENT, b"\xff"*8)
		pair.write(LAST, pack("<HHI", 2190, 300, 0))
		for tick, (x, y, expected) in enumerate(((2190, 300, []), (2190, 300, [17, 12, 13, 13]),
				(2190, 300, []), (0, 0, [17, 12, 13, 13])), 1):
			pair.write(TICKS, 22*tick)
			point(pair, x, y)
			pair.call("touch_map")
			pair.call("pointer_dispatch", results=1)
			messages = [e for e in pair.original.events if e[0] == "message"]
			require([e[1] for e in messages] == expected, messages)
			if expected:
				require([e[2] for e in messages] == [4, 4, 2, 1])
				require(messages[1][3] & 0xffffffffffffffff == 5 | 6 << 32)


def verify(pair):
	stroke(pair)
	pair.reset()
	with tree(pair) as receiver:
		handles(pair)
		messages(pair, receiver)
		dispatch(pair)

	def remove(m, msg, *_):
		event(m, msg)
		if m.read(msg) == 17:
			m.write(m.read(WATCHES)+4, 0, 2)

	pair.reset()
	with tree(pair, remove):
		pair.write(PENDING, pack("<iiB3x", 20, 31, 1))
		pair.call("pointer_dispatch", results=1)
		require([e[1] for e in pair.original.events if e[0] == "message"] == [17])
