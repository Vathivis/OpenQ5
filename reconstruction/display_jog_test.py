"""Check jog controls and queue delivery without external motion."""
from contextlib import contextmanager
from itertools import product
from random import Random
from struct import pack

from display_confirm import ACTIONS
from display_dispatch_test import dispatch, setup
from display_events import MESSAGE, item
from display_images import stack
from display_leveling import MENU, PAGE, UI, menu_fixture, release
from display_print_test import bits, label
from display_prompts import SERVICES
from machine import FLASH, require

AXIS, DISTANCE, STATE, POS = 0x2000c628, UI+0x80, 0x20009a24, 0x20001ff0
CALLS = {**SERVICES, "window_default": 1}
FORMATS = {0x487dc: 2, 0x487e4: 2, 0x487ec: 2}


@contextmanager
def page_fixture(pair, services, formats):
	def format_text(m, out, fmt, a, b):
		size = formats[fmt-FLASH]
		values = (a, b)[:size]+stack(m, max(0, size-2))
		m.events.append(("format", fmt, *values))
		text = f"R{fmt & 255}x{a & 255}".encode()
		m.write(out, text+b"\0")
		return len(text)

	with menu_fixture(pair, services) as result:
		pair.mock("format", format_text)
		pair.mock("caption_text", label("caption"))
		pair.mock("set_label", label("button"))
		yield result


def layouts(pair, result):
	for axis, labels, old, step, failed in product((0, 1, 2, 3, 255), (0, 1, 2), (1, 4),
			(-10, -1, -0.1, 0, 0.1, 1, 8, 10), (False, True)):
		pair.write(AXIS, axis, 1)
		pair.write(DISTANCE, bits(step))
		pair.write(MENU+0x32, 2, 1)
		pair.write(MENU+2, old, 1)
		pair.write(UI+0x1ed, labels, 1)
		if failed:
			result["button_create"] = 0
		else:
			result.pop("button_create", None)
		pair.call("menu_04")
		require(pair.original.read(PAGE, 1) == 4)
		require(pair.original.read(MENU+0x32, 1) == 2+(old != 4))
		events = pair.original.events
		require(sum(e[0] == "button_create" for e in events) == 5)
		require(sum(e[0] == "caption" for e in events) == 3)
		require(any(e[0] == "button" for e in events) == bool(labels))
	for axis, labels in product(range(256), (0, 1)):
		pair.write(AXIS, axis, 1)
		pair.write(UI+0x1ed, labels, 1)
		pair.call("menu_04_axis")
		require(pair.original.events[0][2] == FLASH+0x487f4+16*min(axis, 2))
	for a, b, c in product((0, 0x80000000, 1, 0x7f800000, 0xffc00042, bits(-1.25)), repeat=3):
		pair.write(POS, pack("<III", a, b, c))
		pair.call("menu_04_refresh")


def buttons(pair):
	pair.write(AXIS+2, 9, 2)
	for index in range(5):
		pair.write(AXIS+12+24*index, index+2, 2)


def events(pair, result):
	buttons(pair)
	for valid, state, axis, h, action, step in product((0, 1), (0, 4, 5), (0, 1, 2, 255),
			(-1, 0, 2, 3, 4, 5, 6), (0, 2), (-10, -1, -0.1, 0, 0.1, 1, 10, 10.99)):
		result["window_valid"] = valid
		pair.write(AXIS, axis, 1)
		pair.write(STATE, state, 1)
		pair.write(DISTANCE, bits(step))
		pair.write(ACTIONS+40, b"\0\x13")
		release(pair, "menu_04_event", h, action=action)
		queued = action == 2 and state != 4 and h in (0, 2, 3)
		require(pair.original.read(ACTIONS+40, 2) == (1 if queued else 0x1300))
		if queued:
			require(pair.original.read(ACTIONS+38, 2) == (1005 if not h else 1005+min(axis, 2)))
			require(pair.original.read(DISTANCE) == (bits(abs(step)) | ((h == 3) << 31)))
		if h == 4 and action == 2 and abs(step) >= 10:
			require(pair.original.read(DISTANCE) == bits(0.1))
	for code in (0, 12, 13, 15, 20, 99):
		release(pair, "menu_04_event", 3, code=code)
		require(bool(pair.original.events) == (code not in (12, 13, 15)))


def connected(pair):
	pair.reset()
	pair.call("desktop_init")
	item(pair, 9, (0, 30, 319, 239), FLASH+0x47fc5, parent=1)
	setup(pair, 3)
	buttons(pair)
	pair.write(STATE, 0, 1)
	pair.write(ACTIONS+40, b"\0\0")
	with page_fixture(pair, CALLS, FORMATS), dispatch(pair):
		for axis, button, distance in product((0, 1, 2), (2, 3), (0.1, 1, 10)):
			pair.write(AXIS, axis, 1)
			pair.write(DISTANCE, bits(distance))
			pair.write(MESSAGE, pack("<IHhI", 38, 9, button, 2))
			pair.call("window_send", 9, MESSAGE)
			pair.call("poll_ui_event")
			require([e[0] for e in pair.original.events] ==
				["relative_move", "report_position", "save_resume_position", "millis"])
			movement = pair.original.events[0]
			require(movement[1+axis] >> 31 == (button == 3))
			require(all(movement[1+i] == 0 for i in range(4) if i != axis))


def verify(pair):
	pair.reset(Random(0x48260).randbytes(65536))
	with page_fixture(pair, CALLS, FORMATS) as result:
		layouts(pair, result)
		events(pair, result)
	connected(pair)
