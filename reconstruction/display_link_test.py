"""Check screen 23 status, QR coordinates, cached redraws and restart confirmation."""
from itertools import product
from random import Random
from struct import pack

from display_events import MESSAGE, item
from display_images import callbacks
from display_jog_test import CALLS
from display_leveling import MENU, PAGE, UI, menu_fixture, release
from display_prompts import DIALOG, prompts
from display_qr_grid_test import GRID, SIZE
from display_qr_test import install
from machine import FLASH, require

STATE, TEXT, FLAGS, LABEL = 0x20008790, 0x200087f8, 0x2000cce8, 0x2000aca0
WINDOW, REQUEST, CAPTION, BACK = FLAGS+4, FLAGS+6, FLAGS+8, FLAGS+12
SERVICES = {**CALLS, "gui_fill": 4, "qr_encode": 1, "dialog_screen": 1}


def changed(m, msg, *_):
	m.events.append(("change", m.read(msg), m.read(msg+4, 2), m.read(msg+8)))


def enabled(pair):
	pair.reset()
	with callbacks(pair, {"receive": changed}) as cb:
		for flags, enable, receive in product((*range(128), 0x7fff, 0xffff), (0, 1), (0, 1)):
			addr = item(pair, 4, (0, 0, 79, 39), cb["receive"] if receive else 0, flags=flags)
			pair.call("window_enable" if enable else "window_disable", 4)
			after = flags & ~16 if enable else flags | 16
			require(pair.original.read(addr+28, 2) == after)
			expected = [("change", 40, 4, enable)] if receive and after != flags else []
			require(pair.original.events == expected)


def initialize(pair):
	pair.reset()
	pair.call("desktop_init")
	pair.write(0x2000ae38, pack("<IB3x", 803, 0))
	pair.write(LABEL, pack("<9I", *(0x20004500+i*12 for i in range(9))))
	item(pair, 1, (240, 30, 318, 238), FLASH+0x4a0c9)
	item(pair, 4, (240, 80, 319, 119), 0, parent=1)
	pair.write(WINDOW, pack("<5h", 1, 4, 2, 0, 3))


def fills(pair, side):
	events = [event for event in pair.original.events if event[0] == "gui_fill"]
	require(events and events[0] == ("gui_fill", 10, 35, 200, 225))
	expected = []
	if 0 < side <= 80:
		width = min(39, 80//side)*2
		for x, y in product(range(side), repeat=2):
			if pair.original.read(GRID+21*x+y, 1) == 1:
				left, top = 40+x*width, 55+y*width
				expected.append(("gui_fill", left, top, left+width-1, top+width-1))
	require(events[1:] == expected)


def screens(pair, results):
	rng = Random(0x4a178)
	for side, cached, labels, old in product((0, 1, 2, 3, 5, 7, 9, 15, 16, 20, 21, 22, 25, 27,
			40, 41, 79, 80, 81, 255), (0, 1), (0, 1), (1, 23)):
		pair.write(GRID, bytes(rng.choices((0, 1, 2, 255), k=1800)))
		pair.write(SIZE, side)
		pair.write(TEXT, b"Q5\0")
		pair.write(MENU+1, old, 1)
		pair.write(MENU+0x32, 1, 1)
		pair.write(STATE, 18, 1)
		pair.write(UI+0x1ed, labels, 1)
		pair.write(FLAGS, bytes((0, cached, 17)))
		results["qr_encode"] = labels
		pair.call("menu_23")
		e = pair.original.events
		require(pair.original.read(PAGE, 1) == 23 and pair.original.read(MENU+0x32, 1) == 1+(old != 23))
		require(e.count(("qr_encode", TEXT)) == 1-cached)
		require(("draw_text_at", TEXT, 15, 200) in e)
		require(sum(t[0] == "set_label" for t in e) == 1+labels)
		fills(pair, side)


def updates(pair):
	pair.write(GRID, bytes(441))
	pair.write(SIZE, 3)
	for state, same, pending, cached, text, disabled in product(range(256), (0, 1), (0, 1),
			(0, 1), (0, 1), (0, 1)):
		if state not in (0, 16, 17, 18, 19, 255) and (pending or cached or disabled):
			continue
		pair.write(STATE, state, 1)
		pair.write(TEXT, b"Code\0" if text else b"\0")
		pair.write(FLAGS, bytes((pending, cached, state if same else state ^ 1)))
		addr = item(pair, 4, (0, 0, 79, 39), 0, parent=1, flags=2+16*disabled)
		pair.call("menu_23_refresh")
		e = pair.original.events
		require(pair.original.read(FLAGS+1, 1) == text)
		require(pair.original.read(FLAGS+2, 1) == state)
		require(e.count(("qr_encode", TEXT)) == (text and not cached))
		if text and not cached:
			require(("draw_text_at", TEXT, 10, 200) in e)
		if pending or not same:
			slot = 2 if state == 18 and pending else {16: 8, 17: 3, 18: 6}.get(state, 7)
			require(("caption_text", 2, 0x20004500+slot*12) in e)
			require(bool(pair.original.read(addr+28, 2) & 16) == (state != 18 or bool(pending)))


def events(pair, result):
	for msg, action, handle, state, valid in product((12, 13, 15, 20, 38, 40, 255), (0, 1, 2),
			(0, 2, 3, 4), (0, 16, 17, 18, 255), (0, 1)):
		result["window_valid"] = valid
		pair.write(STATE, state, 1)
		release(pair, "menu_23_event", handle, msg, action)
		active = msg == 38 and action == 2
		require((("dialog_screen", 6) in pair.original.events) == (active and state == 18 and handle == 4))
		require((("menu_back",) in pair.original.events) == (active and handle == 3))
	pair.write(MESSAGE, pack("<IHhI", 38, 1, 3, 2))
	pair.call("window_deliver", 1, MESSAGE)
	require(("menu_back",) in pair.original.events)


def connected(pair):
	initialize(pair)
	install(pair)
	pair.write(TEXT, b"Q5:123456\0")
	pair.write(STATE, 18, 1)
	with prompts(pair, {**CALLS, "gui_fill": 4, "buffer_write": 3}):
		pair.call("menu_23", limit=1200000)
		fills(pair, 21)
		pair.call("menu_23_refresh")
		require(not any(t[0] == "gui_fill" for t in pair.original.events))
		release(pair, "menu_23_event", pair.original.read(REQUEST, 2))
		require(pair.original.read(DIALOG, 1) == 6)
		release(pair, "dialog_event", pair.original.read(DIALOG+12, 2))
		require(("buffer_write", 5, 0, 0) in pair.original.events)
		require(pair.original.read(FLAGS, 1) == 1)
		pair.call("menu_23_refresh")
		require(pair.call("window_enabled", 4, results=1) == 0)


def verify(pair):
	enabled(pair)
	initialize(pair)
	with menu_fixture(pair, SERVICES) as result:
		screens(pair, result)
		updates(pair)
		events(pair, result)
	connected(pair)
