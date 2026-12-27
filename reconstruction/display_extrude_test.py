"""Check extruder button handling and signed length display at all format boundaries."""
from itertools import product
from random import Random
from struct import pack

from display_confirm import ACTIONS
from display_dispatch_test import setup, dispatch
from display_events import MESSAGE, item
from display_jog_test import page_fixture, CALLS, STATE
from display_leveling import MENU, PAGE, UI, release
from display_print_test import FIRST, SECOND, TOOL, TOOLS, bits, sensors
from machine import FLASH, require

WINDOW = 0x2000c328
CHOICE, PREVIOUS, STEP, SPEED, TOTAL = UI+108, UI+109, UI+123, UI+124, WINDOW+152
FORMATS = {0x4c47c: 1, 0x4c484: 2, 0x4c490: 2, 0x4c49c: 2}
ADJUST = {**CALLS, "gui_frame": 4, "gui_fill": 4}


def controls(pair, window, count=6, first=8):
	pair.write(window, 9, 2)
	pair.write(window+2, pack("<hh", 30, 31))
	for index in range(count):
		pair.write(window+first+24*index, index+2, 2)
	pair.write(ACTIONS+40, b"\0\0")


def header(pair, page, code, name, window):
	item(pair, 9, (0, 30, 319, 239), FLASH+code+1, parent=1)
	pair.write(PAGE, page, 1)
	controls(pair, window)
	for msg, action in product((12, 13, 15, 20, 38, 99), (0, 1, 2)):
		pair.write(MESSAGE, pack("<IHhI", msg, 9, 1, action))
		pair.call("window_deliver", 9, MESSAGE)
		release(pair, name, 1, msg, action)


def screens(pair, result):
	pair.write(0x2000ae38, pack("<IB3x", 824, 0))
	for theme, labels, tool, length, speed, old in product((0, 1, 2), (0, 1, 2), (0, 1),
			(-10, -5, -1, 0, 1, 5, 10, 12), (1, 10, 20, 40), (1, 7)):
		pair.write(UI, theme, 1)
		pair.write(UI+0x1ed, labels, 1)
		pair.write(STEP, bytes((length & 255, speed)))
		pair.write(CHOICE, tool, 1)
		pair.write(MENU+0x32, 1, 1)
		pair.write(MENU+1, old, 1)
		pair.write(TOTAL, 123)
		if theme == 2:
			result["button_create"] = 0
		else:
			result.pop("button_create", None)
		pair.call("menu_07")
		require(pair.original.read(TOTAL) == 0)
		require(pair.original.read(MENU+0x32, 1) == 1+(old != 7))
		require(sum(e[0] == "button_create" for e in pair.original.events) == 6)
	for value, theme, labels in product(range(256), (0, 1), (0, 1)):
		pair.write(STEP, value, 1)
		pair.write(UI, theme, 1)
		pair.write(UI+0x1ed, labels, 1)
		pair.call("menu_07_step")
		require(bool(pair.original.events) == (theme == 1 and value in (1, 5, 10, 246, 251, 255)))
	for index, value in product((0, 1), (0, bits(-4.75), bits(15.5), 1, 0x7f800000, 0xffc00302)):
		pair.write(CHOICE, index, 1)
		pair.write((FIRST, SECOND)[index]+8, value)
		pair.call("menu_07_refresh")
		require(pair.original.read(UI+52+4*index) == value)


def events(pair, result):
	header(pair, 7, 0x4b988, "menu_07_event", WINDOW)
	for active, count, choice, previous, h, labels, valid in product((0, 4), (1, 2), (0, 1, 2), (0, 1, 2),
			(0, 2, 3, 4, 5, 6, 7), (0, 1), (0, 1)):
		pair.write(TOOLS, count, 1)
		pair.write(TOOL, 1, 1)
		pair.write(CHOICE, bytes((choice, previous)))
		pair.write(STEP, bytes((251, 10)))
		pair.write(UI+0x1ed, labels, 1)
		pair.write(ACTIONS+40, b"\0\0")
		pair.write(STATE, active, 1)
		result["window_valid"] = valid
		release(pair, "menu_07_event", h)
		if h in (2, 3):
			require(pair.original.read(ACTIONS+41, 1) == (active != 4))
		if h == 7:
			require(pair.original.read(ACTIONS+41, 1) == (count == 2 and previous < 2))
		if h == 4:
			require(pair.original.read(TOTAL) == 0)
	pair.write(STATE, 0, 1)
	pair.write(CHOICE, 1, 1)
	boundaries = (-2147483648, -999, -998, -99, -98, 0, 998, 999, 9998, 9999, 2147483647)
	for total, step, h in product(boundaries, (-128, -10, -5, -1, 0, 1, 5, 10, 127), (2, 3)):
		pair.write(STEP, step & 255, 1)
		change = -128 if step == -128 else abs(step)*(1 if h == 2 else -1)
		pair.write(TOTAL, (total-change) & 0xffffffff)
		release(pair, "menu_07_event", h)
		require(pair.original.read(TOTAL) == total & 0xffffffff)
		expected = 0x4c484 if -98 <= total <= 998 else 0x4c490 if -998 <= total <= 9998 else 0x4c49c
		require(pair.original.events[-2][1] == FLASH+expected)
	for value in range(256):
		pair.write(STEP, bytes((value, value)))
		release(pair, "menu_07_event", 5)
		release(pair, "menu_07_event", 6)


def connected(pair):
	pair.reset()
	setup(pair, 3)
	controls(pair, WINDOW)
	pair.write(CHOICE, 0, 1)
	pair.write(STATE, 0, 1)
	with page_fixture(pair, ADJUST, FORMATS), dispatch(pair):
		for h, step, speed in product((2, 3), (1, 5, 10), (1, 10, 20)):
			pair.write(STEP, bytes((step, speed)))
			release(pair, "menu_07_event", h)
			pair.call("poll_ui_event")
			call = pair.original.events[0]
			require(call[:4] == ("probe_move", 0, 0, 0) and call[4] >> 31 == (h == 3))
			require(call[5:] == (bits(speed), 1, 0, 1))


def verify(pair):
	pair.reset(Random(0x4be02).randbytes(65536))
	sensors(pair, 2)
	with page_fixture(pair, ADJUST, FORMATS) as result:
		screens(pair, result)
	pair.reset()
	pair.call("desktop_init")
	sensors(pair, 2)
	with page_fixture(pair, ADJUST, FORMATS) as result:
		events(pair, result)
	connected(pair)
