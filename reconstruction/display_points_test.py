"""Check the three leveling indicators and point offsets without moving a printer."""
from itertools import product
from random import Random
from struct import pack

from display_confirm import ACTIONS
from display_dispatch_test import dispatch, setup
from display_events import MESSAGE, item
from display_extrude_test import controls
from display_jog_test import CALLS
from display_leveling import LEVEL, MENU, PAGE, UI, menu_fixture, release
from display_print_test import bits
from display_rates_test import value_fixture
from machine import FLASH, require

WINDOW = 0x2000c27c
MOVE, STEP, SHOWN, TOTAL = 0x200027fc, 0x20002800, 0x2000ce78, 0x2000ce7c
FORMATS = {FLASH+0x5635c: 2}
POINT_SERVICES = {k: v for k, v in CALLS.items() if k != "menu_33"}
VALUES = (0, 0x80000000, 1, bits(-1.125), bits(-0.05), bits(0.05)-1, bits(0.05), bits(0.05)+1, bits(0.1),
	bits(2.5), 0x7f7fffff, 0x7f800000, 0xff800000, 0x7fc02345)


def indicator(pair):
	pair.reset()
	with menu_fixture(pair, {"button_image": 3, "wait_motion": 0, "print_time_label": 0}):
		for index in range(3):
			pair.write(LEVEL+0xf8+24*index, 20+index, 2)
		for state, frame, waiting in product((*range(6), 255), (0, 1, 2, 255, 0xfffe, 0xffff), (0, 1, 2)):
			pair.write(LEVEL+1, bytes((waiting, 0, state)))
			pair.write(LEVEL+6, frame, 2)
			pair.call("level_refresh")
			images = [e for e in pair.original.events if e[0] == "button_image"]
			require(len(images) == (3 if 1 <= state <= 3 else 0))
			require(pair.original.read(LEVEL+6, 2) == (frame+bool(images)) & 65535)
			if images:
				require(images[-1][1] == 19+state and images[-1][3] == 1)
			require((("wait_motion",) in pair.original.events) == (waiting == 1))
			require(pair.original.read(LEVEL+3, 1) == (3 if waiting == 1 else state))
		pair.write(PAGE, 29, 1)
		pair.write(LEVEL+3, 1, 1)
		for i in range(8):
			pair.write(0x2000cbb6, i % 2, 2)
			pair.call("refresh_screen")
			require(any(t[0] == "button_image" for t in pair.original.events) == bool(i % 2))


def screens(pair, result):
	for old, labels, step, fail in product((1, 33), (0, 1, 2), VALUES, (0, 1)):
		pair.write(MENU+0x32, 1, 1)
		pair.write(MENU+1, old, 1)
		pair.write(UI+0x1ed, labels, 1)
		pair.write(STEP, step)
		pair.write(MOVE, bits(1))
		pair.write(SHOWN, bits(2))
		pair.write(TOTAL, bits(3))
		if fail:
			result["button_create"] = 0
		else:
			result.pop("button_create", None)
		pair.call("menu_33")
		require(pair.original.read(MOVE) == pair.original.read(SHOWN) == 0)
		require(pair.original.read(TOTAL) == bits(3))
		require(pair.original.read(MENU+0x32, 1) == 1+(old != 33))
		require(sum(t[0] == "button_create" for t in pair.original.events) == 7)
		require(sum(t[0] == "button" for t in pair.original.events) == (7 if labels else 0))
	for value in VALUES:
		pair.write(SHOWN, value)
		pair.call("menu_33_refresh")


def events(pair, result):
	controls(pair, WINDOW, 7, 4)
	item(pair, 9, (0, 30, 319, 239), FLASH+0x55c15, parent=1)
	for code, action, h in product((12, 13, 15, 20, 38, 40, 99), (0, 1, 2), (1, 2, 5, 6, 7, 8)):
		pair.write(MESSAGE, pack("<IHhI", code, 9, h, action))
		pair.call("window_deliver", 9, MESSAGE)
		release(pair, "menu_33_event", h, code, action)
	for step, value, h in product(VALUES, VALUES, (2, 3, 4, 5, 6, 7, 8)):
		pair.write(STEP, step)
		pair.write(UI+0x1ed, value & 1, 1)
		pair.write(MOVE, value)
		pair.write(SHOWN, value ^ 0x80000000)
		pair.write(TOTAL, value+1)
		pair.write(ACTIONS+40, b"\0\0")
		result["window_valid"] = step & 1
		release(pair, "menu_33_event", h)
		if h <= 6:
			require(pair.original.read(ACTIONS, 2) == (5008, 5009, 5011, 5010, 5012)[h-2])
		if h in (2, 3, 6):
			require(pair.original.read(SHOWN) == 0)
			require(pair.original.read(TOTAL) == (value+1 if h == 6 else 0))
		if h == 7:
			require(pair.original.read(MENU+0x34, 1) == 33)
		if h == 8:
			require(pair.original.read(STEP) == bits(0.1 if step == bits(0.05) else 0.05))


def connected(pair):
	pair.reset()
	setup(pair, 3)
	controls(pair, WINDOW, 7, 4)
	pair.write(STEP, bits(0.05))
	with value_fixture(pair, POINT_SERVICES, FORMATS), dispatch(pair):
		for h, name in ((2, "level_point"), (5, "level_raise"), (5, "level_raise"),
				(4, "level_lower"), (6, "level_record"), (3, "level_point")):
			release(pair, "menu_33_event", h)
			pair.call("poll_ui_event")
			require(any(t[0] == name for t in pair.original.events))
			if h == 6:
				require(pair.original.events[0][3] == bits(0.05))
			if h == 3:
				require(("wait_motion",) in pair.original.events)


def verify(pair):
	indicator(pair)
	pair.reset(Random(0x55e5e).randbytes(65536))
	with value_fixture(pair, POINT_SERVICES, FORMATS) as result:
		screens(pair, result)
	pair.reset()
	pair.call("desktop_init")
	with value_fixture(pair, POINT_SERVICES, FORMATS) as result:
		events(pair, result)
	connected(pair)
