"""Check focus, parent notification, effects and a rotated widget border."""
from itertools import product
from struct import pack, unpack

from display_assets_test import regions
from display_bus import lcd, DATA, PANEL
from display_events import MESSAGE, address, item
from display_geometry_test import windows
from display_images import callbacks
from display_lifecycle_test import FOCUS
from display_shapes import DRAW, CLIP
from display_visible_test import CURRENT
from machine import FLASH, require

RECT, EFFECT, POINT, NESTED = 0x20004500, 0x20004520, 0x20004540, 0x20004560
PLAIN, BORDER, BEVEL = (FLASH+i for i in (0x72f48, 0x72ba4, 0x71ed4))
STYLES = (PLAIN, BORDER, BEVEL, EFFECT)
OBJECT = address(2)


def receive(m, message, *_):
	code, target, source, data = unpack("<IhhI", m.cpu.mem_read(message, 12))
	m.events.append((code, target, source, data) if code in (31, 38) else (code, target))


def edge(m, rect, *_):
	m.events.append(("edge", *unpack("<4h", m.cpu.mem_read(rect, 8))))


def send(pair, code, payload):
	pair.write(MESSAGE, pack("<IhhI", code, 2, 3, payload))
	return pair.call("widget_message", 2, MESSAGE, results=1)


def messages(pair, token):
	for flags, identifier, code, payload in product((0, 1, 16, 17, 0xffff), (0, 11, 0x8000, 0xffff),
			(0, 11, 12, 14, 15, 21, 22, 31, 32, 38, 0x301), (0, 1, 2, 0xdeadbeef)):
		windows(pair, token)
		pair.write(OBJECT+32, pack("<IHH", PLAIN, identifier, flags))
		require(send(pair, code, payload) == (code not in (21, 22, 31, 32)))
		m = pair.original
		if code == 21:
			require(m.read(MESSAGE+8) == (identifier | (0xffff0000 if identifier & 0x8000 else 0)))
		if code == 22:
			require(m.read(OBJECT+36, 2) == payload & 65535)
		if code == 31:
			require(m.read(MESSAGE+8) == 0)
			require(m.read(OBJECT+38, 2) == ((flags & ~1) | (payload == 1)))
			require(m.events == [(38, 1, 2, 8 if payload == 1 else 9)])
		if code == 32:
			require(m.read(MESSAGE+8) == bool(flags & 16))

	for flags, action, previous in product((0, 8, 16, 17, 0x110), (0, 1, 2, 255), (0, 2, 4)):
		windows(pair, token)
		pair.write(OBJECT+38, flags, 2)
		pair.write(FOCUS, previous, 2)
		pair.write(POINT, pack("<iiB3x", -7, 188, action))
		require(send(pair, 17, POINT) == 1)
		require(pair.original.read(FOCUS, 2) == (2 if flags & 16 and action else previous))
		for pointer in (0, POINT):
			pair.write(NESTED, pack("<IhhI", 12, 3, 0, pointer))
			require(send(pair, 13, NESTED) == (not (pointer and action)))

	for old, new, anchors in product(STYLES, STYLES, (0, 0x80, 0x180, 0x780)):
		windows(pair, token, 2, anchors | 2)
		pair.write(OBJECT+32, old)
		require(send(pair, 0x300, new) == 0)
		require(pair.original.read(OBJECT+32) == new)
		require(send(pair, 20, RECT) == 0)
		width = STYLES.index(new)
		require(unpack("<4h", pair.original.cpu.mem_read(RECT, 8)) == (width, width, 198-width, 182-width))


def borders(pair):
	pair.write(CURRENT, 2, 2)
	for x, y, vertical, explicit, width in product((0, 3, -5), (0, 4, -7), (0, 8), (False, True), (0, 1, 3)):
		item(pair, 2, (x, y, x+23, y+15), 0)
		pair.write(OBJECT+32, pack("<IHH", EFFECT, 19, vertical))
		pair.write(EFFECT+20, width)
		raw = (2, 1, 16, 12) if explicit else (0, 0, 23, 15)
		pair.write(RECT, pack("<4h", *raw))
		left, top, right, bottom = raw
		if vertical:
			left, top, right, bottom = 23-bottom, left, 23-top, right
		for i in range(5):
			dirty = [left+width, top+width, right-width, bottom-width]
			if i:
				dirty[i-1] += -1 if i <= 2 else 1
			pair.write(OBJECT+8, pack("<4h", *(v-(x, y)[j%2] for j, v in enumerate(dirty))))
			pair.call("widget_border", OBJECT, RECT if explicit else 0)
			require(pair.original.events == ([("edge", left, top, right, bottom)] if i else []))


def connected(pair):
	pair.reset()
	item(pair, 2, (0, 0, 15, 13), 0)
	pair.write(CURRENT, 2, 2)
	pair.write(OBJECT+8, pack("<4h", 0, 0, 15, 13))
	pair.write(PANEL, 0x9341, 2)
	pair.write(CLIP, pack("<4h", 0, 0, 23, 23))
	pair.write(DRAW+20, 1, 1)
	with lcd(pair), regions(pair, 1):
		for style, vertical in product(STYLES[:3], (0, 8)):
			pair.write(OBJECT+32, pack("<IHH", style, 13, vertical))
			pair.call("widget_border", OBJECT, 0)
			require(any(t[:2] == ("write", DATA) for t in pair.original.events) == (style != PLAIN))


def verify(pair):
	pair.reset()
	with callbacks(pair, {"receive": receive, "edge": edge}) as methods:
		pair.write(EFFECT, pack("<6I", 0, 0, 0, methods["edge"], 0, 3))
		messages(pair, methods["receive"])
		borders(pair)
	connected(pair)
