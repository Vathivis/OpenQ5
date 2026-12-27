"""Check the heater selector, paired targets and the action sent by a release."""
from itertools import product
from random import Random
from struct import pack

from display_confirm import ACTIONS
from display_dispatch_test import MACHINE, dispatch
from display_extrude_test import ADJUST, controls, header
from display_leveling import MENU, PAGE, UI, release
from display_print_test import FIRST, SECOND, TOOLS, bits, sensors
from display_rates_test import value_fixture
from machine import FLASH, require

WINDOW = 0x2000c590
SELECT, STEP, FROM = UI+108, UI+111, MENU+0x34
FORMATS = {FLASH+0x51e6c: 1, FLASH+0x51e70: 0, FLASH+0x51f3c: 2}
TARGETS = pack("<6f", 202, 200, 61, 190, 185, 49)


def layouts(pair, results):
	pair.write(0x2000ae38, pack("<IB3x", 999, 0))
	for theme, labels, tool, bed, step, old, source in product((0, 1, 2), (0, 1), (0, 1), (0, 1),
			(0, 1, 5, 10), (1, 9), (1, 3, 31)):
		pair.write(UI, theme, 1)
		pair.write(UI+0x1ed, labels, 1)
		pair.write(SELECT, bytes((tool, 0, bed, step)))
		pair.write(MENU+0x32, 1, 1)
		pair.write(MENU+1, old, 1)
		pair.write(FROM, source, 1)
		if theme == 2:
			results["button_create"] = 0
		else:
			results.pop("button_create", None)
		pair.call("menu_09")
		require(pair.original.read(PAGE, 1) == 9)
		require(pair.original.read(MENU+0x32, 1) == 1+(old != 9))
		require(sum(t[0] == "button_create" for t in pair.original.events) == 6)
		require(sum(t[0] == "caption" for t in pair.original.events) == 2)
		require(bool(labels) == any(t[0] == "button" for t in pair.original.events))


def readings(pair):
	values = (0, bits(-12.75), bits(22.5), bits(4999.875), bits(5000), bits(5000.5), 1,
		0x80000000, 0x7f800000, 0xff800000, 0x7fc00234)
	for count, tool, bed, source, value in product((1, 2), (0, 1), (0, 1), (1, 3, 31), values):
		sensors(pair, count)
		pair.write(SELECT, bytes((tool, 0, bed, 10)))
		pair.write(FROM, source, 1)
		slot = UI+52+4*tool
		pair.write(slot, bits(12.25))
		pair.write((FIRST, SECOND)[tool]+8, value)
		pair.call("menu_09_refresh")
		expected = bits(12.25) if bed or value == bits(5000) else value
		require(pair.original.read(slot) == expected)


def selectors(pair):
	header(pair, 9, 0x513a8, "menu_09_event", WINDOW)
	for count, has_bed, tool, previous, bed, h in product((1, 2), (0, 1, 2), (0, 1), (0, 1, 2),
			(0, 1, 2), (0, 4, 6, 7)):
		pair.write(TOOLS, bytes((count, has_bed)))
		pair.write(SELECT, bytes((tool, previous, bed, 5)))
		pair.write(ACTIONS+40, b"\0\0")
		pair.write(UI+64, TARGETS)
		release(pair, "menu_09_event", h)
		if h == 7:
			require(pair.original.read(ACTIONS+41, 1) == (count == 2 and previous < 2))
		if h == 6:
			index = 2 if bed else tool
			require(pair.original.read(UI+64+4*index) == pair.original.read(UI+76+4*index) == 0)
			require(pair.original.read(ACTIONS, 2) == (1081 if bed else 1083 if count == 2 and tool else 1082))
	for step, theme, labels in product(range(256), (0, 1), (0, 1)):
		pair.write(UI, theme, 1)
		pair.write(UI+0x1ed, labels, 1)
		pair.write(STEP, step, 1)
		release(pair, "menu_09_event", 5)
		require(pair.original.read(STEP, 1) == {1: 5, 5: 10, 10: 1}.get(step, step))


def edits(pair):
	values = (bits(-2), 0x80000000, 1, bits(5), bits(119.5), bits(120.5), bits(250.75),
		bits(260.75), bits(261.75), bits(300), 0x7f800000, 0xff800000, 0x7fc01234)
	pair.write(MACHINE+0x6c, pack("<ff", 261.75, 120.5))
	for tool, bed, source, step, value, h in product((0, 1), (0, 1), (1, 3, 31),
			(0, 1, 5, 10, 255), values, (2, 3)):
		pair.write(SELECT, bytes((tool, 0, bed, step)))
		pair.write(ACTIONS+40, b"\0\0")
		pair.write(FROM, source, 1)
		slot = UI+(64 if source == 3 else 76)+(8 if bed else 4*tool)
		pair.write(slot, value)
		release(pair, "menu_09_event", h)
		require(pair.original.read(ACTIONS, 2) == 108+2*bed+h-2)
		if value == bits(300) and step == 1:
			expected = 299 if h == 3 else 120.5 if bed else 261.75
			require(pair.original.read(slot) == bits(expected))
	pair.write(TOOLS+1, 0, 1)
	pair.write(ACTIONS+40, b"\0\0")
	for h in (2, 3):
		release(pair, "menu_09_event", h)
		require(pair.original.read(ACTIONS+41, 1) == 0)


def connected(pair):
	sensors(pair)
	controls(pair, WINDOW)
	with dispatch(pair):
		for h, tool, bed, live in product((2, 3, 6), (0, 1), (0, 1), (0, 1)):
			pair.write(SELECT, bytes((tool, 0, bed, 5)))
			pair.write(FROM, 3 if live else 1, 1)
			pair.write(0x20009a24, live, 1)
			pair.write(UI+64, TARGETS)
			release(pair, "menu_09_event", h)
			pair.call("poll_ui_event")
			call = pair.original.events[0]
			group = 64 if live and not (bed and h == 3) else 76
			if bed:
				require(call == ("set_bed_target", pair.original.read(UI+group+8), 0))
			else:
				require(call == ("set_hotend_target", pair.original.read(UI+group+4*tool), tool, 0, 0))


def verify(pair):
	pair.reset(Random(0x5192e).randbytes(65536))
	sensors(pair)
	pair.write(UI+64, TARGETS)
	with value_fixture(pair, ADJUST, FORMATS) as result:
		layouts(pair, result)
		readings(pair)
	pair.reset()
	pair.call("desktop_init")
	sensors(pair)
	with value_fixture(pair, ADJUST, FORMATS):
		selectors(pair)
		sensors(pair)
		edits(pair)
		connected(pair)
