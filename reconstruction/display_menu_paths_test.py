"""Check window ordering, initial menu choices and updates from display callbacks."""
from itertools import product
from struct import pack

import display_extrude_test as extrude
import display_rates_test as rates
import display_heat_test as heat
import display_link_test as link
from display_dirty_test import DESKTOP, PENDING
from display_events import MESSAGE, ROOT, item
from display_extrude_test import ADJUST, controls
from display_grid_test import screen
from display_images import callbacks
from display_leveling import MENU, UI, menu_fixture, release
from display_print_test import sensors
from display_qr_grid_test import GRID, SIZE
from display_rates_test import value_fixture
from display_storage_test import obj
from machine import FLASH, require


def windows(pair):
	for top, second, third in product((2, 10), repeat=3):
		pair.reset()
		m = pair.original
		root = pair.call("window_new", 0, 0, 320, 240, -1, 2, 0, 0, results=1)
		require(root == m.read(ROOT, 2) == 1)
		pair.write(DESKTOP, root, 2)
		order = []
		for index, flags in enumerate((top, second, third)):
			h = pair.call("window_create", 8*index, 4*index, 40, 35, flags, 0, 0, results=1)
			order.append((flags & 8, h))
			child = m.read(obj(pair, root)+24, 2)
			for _, expected in sorted(order):
				require(child == expected and m.read(obj(pair, child)+22, 2) == root)
				child = m.read(obj(pair, child)+26, 2)
			require(not child)
		# The transparent window needs the desktop and all three windows
		# below it to repaint only their intersection with its bounds.
		overlay = pair.call("window_new", 14, 6, 12, 12, root, 3, 0, 0, results=1)
		for h, flags in enumerate((2, top, second, third), 1):
			pair.write(obj(pair, h)+28, flags, 2)
			pair.write(obj(pair, h)+8, b"\xdd"*8)
		pair.write(PENDING, 0, 2)
		pair.write(MESSAGE, pack("<IhhI", 40, overlay, 0, 0))
		pair.call("window_default", MESSAGE)
		require(m.read(PENDING, 2) == 4)
		for h in range(1, 5):
			expected = (16, 8, 25, 17) if h == 4 else (14, 6, 25, 17)
			require(m.cpu.mem_read(obj(pair, h)+8, 8) == pack("<4h", *expected))
		pair.call("window_default", MESSAGE)
		require(m.read(PENDING, 2) == 4)


def options(pair):
	pair.reset()
	with menu_fixture(pair):
		for previous, labels, toggle, count in product((1, 3, 5, 6, 12), (0, 1), (0, 1), (0, 2, 5)):
			pair.write(UI+0x9f, toggle, 1)
			pair.write(UI+0xc0, count, 1)
			used = screen(pair, 27, previous, labels, 0)
			require(used == 3+toggle+min(count, 5-toggle))
			require(pair.original.cpu.mem_read(MENU+2, 2) == bytes([previous, 27]))


def sources(pair):
	pair.reset()
	m = pair.original
	sensors(pair)
	controls(pair, heat.WINDOW)
	pair.write(UI+0x1ed, 1, 1)
	pair.write(UI+64, heat.TARGETS)
	pair.write(0x2000ab68, pack("<3I", 0x20003240, 0x20003280, 0x200032c0))
	with value_fixture(pair, ADJUST, heat.FORMATS):
		for count, has_bed in ((2, 1), (1, 1), (2, 0), (1, 0)):
			pair.write(heat.TOOLS, bytes([count, has_bed]))
			pair.write(heat.SELECT, bytes([0, 0, 0, 5]))
			sequence = list(range(1, count))+[2]*has_bed+[0]
			for source in sequence*2:
				release(pair, "menu_09_event", 4)
				require(("button", 4, 0x20003240+64*source) in m.events, source, m.events[-4:])
				icon = (0x51f54, 0x51f44, 0x51f64)[source]
				require(("button_image", 4, FLASH+icon, 0) in m.events)


def codes(pair):
	link.initialize(pair)
	m = pair.original
	with menu_fixture(pair, link.SERVICES):
		for state, restart, present in product((0, 16, 17, 18, 19, 255), (0, 1), (0, 1)):
			pair.write(link.FLAGS, bytes((restart, 1, state)))
			pair.write(link.STATE, state, 1)
			pair.write(link.TEXT, b"Q5\0" if present else b"\0")
			pair.write(SIZE, 3)
			pair.call("menu_23")
			slot = 2 if state == 18 and restart else {16: 8, 17: 3, 18: 6}.get(state, 7)
			require(("caption_text", 2, 0x20004500+12*slot) in m.events)
			require(m.read(link.FLAGS, 1) == (state == 18 and restart))
			require(m.read(link.FLAGS+1, 1) == present)
			require(pair.call("window_enabled", 4, results=1) == (state == 18 and not restart))
		# Test both refresh paths with and without a status change. Use the
		# bottom-right dark cell so both endpoints of the scale are checked.
		pair.write(link.STATE, 17, 1)
		pair.write(link.TEXT, b"Q5\0")
		for side, previous in product((1, 2, 7, 21, 25, 40, 41, 79, 80), (16, 17)):
			pair.write(link.FLAGS, bytes((0, 0, previous)))
			pair.write(GRID, bytes(1800))
			pair.write(SIZE, side)
			pair.write(GRID, 1, 1)
			pair.write(GRID+22*(side-1), 1, 1)
			pair.call("menu_23_refresh", limit=500000)
			link.fills(pair, side)
			require(("draw_text_at", link.TEXT, 10, 200) in m.events)

def redraw(pair):
	# A synthetic request widget discards the displayed symbol on message
	# 40. The menu must inspect its cache flag again after notification.
	def invalidate(m, message, *_):
		require(m.read(message) == 40 and m.read(message+4, 2) == 4)
		m.events.append(("discard", m.read(link.FLAGS+1, 1)))
		m.write(link.FLAGS+1, 0, 1)

	link.initialize(pair)
	with callbacks(pair, {"receive": invalidate}) as cb, menu_fixture(pair, link.SERVICES):
		for side, state in product((0, 1, 2, 7, 21, 25, 40, 41, 79, 80, 81), (16, 18)):
			item(pair, 4, (240, 80, 319, 119), cb["receive"], parent=1, flags=18 if state == 18 else 2)
			pair.write(link.FLAGS, bytes((0, 1, state)))
			pair.write(link.TEXT, b"T\0")
			pair.write(link.STATE, state, 1)
			pair.write(GRID, bytes(1800))
			pair.write(GRID, 1, 1)
			pair.write(SIZE, side)
			pair.call("menu_23", limit=600000)
			e = pair.original.events
			require(e.count(("discard", 1)) == e.count(("qr_encode", link.TEXT)) == 1)
			require(e.index(("discard", 1)) < e.index(("qr_encode", link.TEXT)))
			require([event[2] for event in e if event[0] == "draw_text_at" and event[1] == link.TEXT] == [15, 10])
			first = [event for event in e[:e.index(("discard", 1))] if event[0] == "gui_fill"]
			second = [event for event in e[e.index(("discard", 1)):] if event[0] == "gui_fill"]
			require(first == second and len(first) == 1+(0 < side <= 80))


def caption_updates(pair):
	# A controlled callback changes the displayed quantity before its
	# formatting pass. Check which values the caller reloads after the call.
	def background(m, handle, color, *_):
		m.events.append(("background", handle, color))
		if handle == m.read(extrude.WINDOW+4, 2):
			m.write(extrude.TOTAL, length & 0xffffffff)

	pair.reset()
	sensors(pair)
	formats = {FLASH+offset: n for offset, n in extrude.FORMATS.items()}
	with value_fixture(pair, ADJUST, formats):
		pair.mock("caption_background", background)
		for length in (-1000, -999, -998, -99, -98, 0, 998, 999, 9998, 9999, 100000):
			for create in (1, 0):
				pair.write(extrude.CHOICE, 0, 1)
				if create:
					pair.call("menu_07")
				else:
					controls(pair, extrude.WINDOW)
					release(pair, "menu_07_event", 4)
				format_key, scale = (0x4c484, 1) if -98 <= length <= 998 else (
					(0x4c490, 10) if -998 <= length <= 9998 else (0x4c49c, 1000))
				value = int(length/scale) & 0xffffffff
				require(("format", FLASH+format_key, 2-create, value) in pair.original.events)

	def fan(m, handle, color, *_):
		m.events.append(("background", handle, color))
		if handle == 31:
			m.write(rates.FAN, reading, 1)

	pair.reset()
	controls(pair, rates.FAN_PAGE)
	with value_fixture(pair, ADJUST, rates.FORMATS):
		pair.mock("caption_background", fan)
		for h, reading in product(range(2, 7), (0, 99, 255)):
			pair.write(rates.FAN, 54, 1)
			release(pair, "menu_08_event", h)
			expected = ("format", FLASH+0x528d0, reading) if reading else ("format", FLASH+0x528d4)
			require(expected in pair.original.events, h, reading, pair.original.events[:7])


def verify(pair):
	windows(pair)
	options(pair)
	sources(pair)
	codes(pair)
	redraw(pair)
	caption_updates(pair)
