"""Check both preset sources, cooling and queue delivery to simulated setters."""
from itertools import product
from random import Random
from struct import pack

from display_confirm import ACTIONS
from display_dispatch_test import dispatch
from display_events import MESSAGE, item
from display_jog_test import CALLS
from display_leveling import MENU, PAGE, UI, release
from display_print_test import FIRST, SECOND, PLATE, bits, sensors
from display_rates_test import value_fixture
from machine import FLASH, require

WINDOW = 0x2000ca2c
TOOL, FAN, NOZZLE, BED, PRESET = UI+108, UI+113, UI+76, UI+84, UI+88
FORMATS = {FLASH+0x48eec: 3, FLASH+0x48ef8: 2}


def layouts(pair, results):
	pair.write(0x2000ae38, pack("<IB3x", 734, 0))
	for labels, old, tool, fail in product((0, 1, 2), (1, 32), (0, 1), (0, 1)):
		pair.write(MENU+0x32, 1, 1)
		pair.write(MENU+1, old, 1)
		pair.write(UI+0x1ed, labels, 1)
		pair.write(TOOL, tool, 1)
		if fail:
			results["button_create"] = 0
		else:
			results.pop("button_create", None)
		pair.call("menu_32")
		require(pair.original.read(PAGE, 1) == 32)
		require(pair.original.read(MENU+0x32, 1) == 1+(old != 32))
		e = pair.original.events
		require(sum(t[0] == "button_create" for t in e) == 3)
		require(sum(t[0] == "caption" for t in e) == 2)
		require(sum(t[0] == "button" for t in e) == (3 if labels else 0))


def labels(pair):
	values = (0, 0x80000000, 1, bits(-12.125), bits(22.5), bits(23.125), bits(4999.875), bits(5000),
		bits(5000.25), 0x7f800000, 0xff800000, 0x7fc00201)
	for tool, current, desired in product((0, 1), values, values):
		pair.write(TOOL, tool, 1)
		slot = UI+52+4*tool
		pair.write(slot, bits(33.25))
		pair.write((FIRST, SECOND)[tool]+8, current)
		pair.write(NOZZLE+4*tool, desired)
		pair.call("menu_32_tool")
		require(pair.original.read(slot) == (bits(33.25) if current == bits(5000) else current))
		pair.write(PLATE+8, current)
		pair.write(BED, desired)
		pair.call("menu_32_bed")


def controls(pair):
	item(pair, 9, (0, 30, 319, 239), FLASH+0x48865, parent=1)
	pair.write(WINDOW, pack("<hhh2xh", 9, 6, 7, 4))
	pair.write(WINDOW+32, 2, 2)
	pair.write(WINDOW+56, 3, 2)
	pair.write(PRESET, pack("<4f", 205.5, 65.5, 230.75, 110.25))
	pair.write(ACTIONS+40, b"\0\0")


def events(pair, results):
	controls(pair)
	for msg, action, handle in product((12, 13, 15, 20, 38, 40, 99), (0, 1, 2), (0, 1, 2, 3, 4, 5)):
		pair.write(MESSAGE, pack("<IHhI", msg, 9, handle, action))
		pair.call("window_deliver", 9, MESSAGE)
		release(pair, "menu_32_event", handle, msg, action)
	for h, tool, valid, head, temperature in product((0, 2, 3, 4, 9), (0, 1), (0, 1), (0, 1, 19),
			(0, bits(22.25), bits(5000), 0xffc00302)):
		results["window_valid"] = valid
		pair.write(ACTIONS+40, bytes((head, head)))
		pair.write(TOOL, tool, 1)
		pair.write((FIRST, SECOND)[tool]+8, temperature)
		pair.write(NOZZLE, pack("<3f", 160, 165, 55))
		pair.write(FAN, 9, 1)
		release(pair, "menu_32_event", h)
		require(pair.original.read(FAN, 1) == (255 if h == 3 else 9))
		if h in (0, 2, 3):
			require(pair.original.read(ACTIONS+2*head, 2) == (5007 if h == 3 else 5006))
			expected = {0: (205.5, 65.5), 2: (230.75, 110.25), 3: (0, 0)}[h]
			require(pair.original.read(NOZZLE+4*tool) == bits(expected[0]))
			require(pair.original.read(BED) == bits(expected[1]))
		elif h == 4:
			require(pair.original.read(MENU+0x34, 1) == 32)
			require(("menu_back",) in pair.original.events)
		else:
			require(not pair.original.events)


def connected(pair):
	controls(pair)
	sensors(pair)
	with dispatch(pair):
		for h, tool in product((0, 2, 3), (0, 1)):
			pair.write(TOOL, tool, 1)
			release(pair, "menu_32_event", h)
			pair.call("poll_ui_event")
			e = pair.original.events
			require(e[0] == ("set_hotend_target", pair.original.read(NOZZLE+4*tool), tool, 0, 0))
			require(e[1] == ("set_bed_target", pair.original.read(BED), 0))
			require((("set_fan", 255, 0) in e) == (h == 3))


def verify(pair):
	pair.reset(Random(0x48abe).randbytes(65536))
	sensors(pair)
	with value_fixture(pair, CALLS, FORMATS) as results:
		layouts(pair, results)
		labels(pair)
	pair.reset()
	pair.call("desktop_init")
	sensors(pair)
	with value_fixture(pair, CALLS, FORMATS) as results:
		events(pair, results)
		connected(pair)
