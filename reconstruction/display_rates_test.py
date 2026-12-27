"""Check fan presets and direction-dependent speed and flow limits."""
from contextlib import contextmanager
from itertools import product
from random import Random
from struct import pack

from display_confirm import ACTIONS
from display_dispatch_test import dispatch
from display_extrude_test import ADJUST, controls, header
from display_images import stack
from display_leveling import MENU, PAGE, UI, menu_fixture, release
from display_print_test import label
from machine import FLASH, require

FAN_PAGE, MODE, RATE_PAGE = 0x2000c460, 0x2000c6ac, 0x2000c6ae
FAN, STEP, SPEED, FLOW = UI+0x71, UI+0x7a, 0x200020c8, 0x200020cc
FORMATS = {FLASH+offset: size for offset, size in ((0x528cc, 0), (0x528d0, 1), (0x528d4, 0),
	(0x52cb0, 0), (0x52cb4, 1), (0x52cb8, 0), (0x52550, 1))}
FORMATS.update({0x20003a80: 0, 0x20003a90: 0})


@contextmanager
def value_fixture(pair, services, formats):
	def format_text(m, out, fmt, a, b):
		size = formats[fmt]
		values = (a, b)[:size]+stack(m, max(0, size-2))
		m.events.append(("format", fmt, *values))
		text = f"X{fmt & 255}".encode()+bytes([65+v%26 for v in values])
		m.write(out, text+b"\0")
		return len(text)

	with menu_fixture(pair, services) as result:
		pair.mock("format", format_text)
		pair.mock("caption_text", label("caption"))
		pair.mock("set_label", label("button"))
		yield result


def layouts(pair, results):
	pair.write(0x2000ae38, pack("<IB3x", 911, 0))
	for labels, old, mode, step, value, fail in product((0, 1, 2), (0, 1), (0, 1, 2), (0, 1, 10), (0, 77, 255), (0, 1)):
		pair.write(UI+0x1ed, labels, 1)
		pair.write(MODE, mode, 1)
		pair.write(FAN, value, 1)
		pair.write(STEP, step, 1)
		if fail:
			results["button_create"] = 0
		else:
			results.pop("button_create", None)
		for page in (8, 10):
			pair.write(MENU+0x32, 1, 1)
			pair.write(MENU+1, page if old else 1, 1)
			pair.call(f"menu_{page:02d}")
			require(pair.original.read(PAGE, 1) == page)
			require(pair.original.read(MENU+0x32, 1) == 2-old)
			e = pair.original.events
			require(sum(t[0] == "button_create" for t in e) == (6 if page == 8 else 5))
			require(bool(labels) == any(t[0] == "button" for t in e))
			pair.call(f"menu_{page:02d}_refresh")
			require(sum(t[0] == "caption" for t in pair.original.events) == 2)


def fan(pair):
	header(pair, 8, 0x525a4, "menu_08_event", FAN_PAGE)
	for value, h in product(range(256), range(2, 8)):
		pair.write(FAN, value, 1)
		pair.write(ACTIONS+40, b"\0\0")
		release(pair, "menu_08_event", h)
		require(pair.original.read(FAN, 1) == (min(value+1, 255), max(value-1, 0), 255, 128, 0, value)[h-2])
		if h < 7:
			require(pair.original.read(ACTIONS, 2) == (112, 113, 1054, 1052, 1050)[h-2])
		else:
			require(pair.original.read(ACTIONS+41, 1) == 0)


def rates(pair):
	controls(pair, RATE_PAGE, count=5, first=6)
	values = (0, 1, 24, 25, 26, 34, 35, 101, 199, 200, 201, 499, 500, 501, 999, 1000, 1001,
		0x7fffffff, 0x80000000, 0xfffffffe)
	for mode, h, step, value in product((0, 1, 2, 255), (2, 3), (0, 1, 10, 255), values):
		pair.write(MODE, mode, 1)
		pair.write(STEP, step, 1)
		pair.write(SPEED, pack("<II", value, value))
		pair.write(ACTIONS+40, b"\0\0")
		release(pair, "menu_10_event", h)
		require(pair.original.read(ACTIONS+41, 1) == (mode <= 1))
		if mode < 2:
			require(pair.original.read(ACTIONS, 2) == 5000+2*mode+h-2)
			updated = pair.original.read(SPEED+4*mode)
			require(updated == pair.original.read(UI+0x1e4+4*mode))
			require(25 <= updated <= (1000 if h == 2 else 200 if mode else 500))
	for mode, step, labels, h in product((0, 1, 2, 255), (0, 1, 10, 255), (0, 1), (0, 1, 4, 5, 6, 9)):
		pair.write(MODE, mode, 1)
		pair.write(STEP, step, 1)
		pair.write(UI+0x1ed, labels, 1)
		release(pair, "menu_10_event", h)
		if h == 5:
			require(pair.original.read(MODE, 1) == (mode == 0))
		if h == 0:
			require(pair.original.read(MODE, 1) == 1)


def connected(pair):
	controls(pair, FAN_PAGE)
	controls(pair, RATE_PAGE, count=5, first=6)
	with dispatch(pair):
		for h, value in product(range(2, 7), (0, 128, 255)):
			pair.write(FAN, value, 1)
			release(pair, "menu_08_event", h)
			pair.call("poll_ui_event")
			require(pair.original.events[0] == ("set_fan", pair.original.read(FAN, 1), 0))
		for h, mode, value in product((2, 3), (0, 1), (25, 125, 750, 1000)):
			pair.write(MODE, mode, 1)
			pair.write(STEP, 10, 1)
			pair.write(SPEED+mode*4, value)
			release(pair, "menu_10_event", h)
			pair.call("poll_ui_event")
			require(pair.original.events[0] == (("set_speed", "set_flow")[mode], pair.original.read(SPEED+mode*4)))


def titles(pair):
	pair.write(0x2000ac14, pack("<2I", 0x20003a80, 0x20003a90))


def verify(pair):
	pair.reset(Random(0x528d8).randbytes(65536))
	titles(pair)
	with value_fixture(pair, ADJUST, FORMATS) as result:
		layouts(pair, result)
	pair.reset()
	pair.call("desktop_init")
	titles(pair)
	with value_fixture(pair, ADJUST, FORMATS):
		fan(pair)
		header(pair, 10, 0x51f70, "menu_10_event", RATE_PAGE)
		rates(pair)
		connected(pair)
