"""Check filament controls with synthetic tool readings and simulated temperature requests."""
from itertools import product
from random import Random
from struct import pack

from display_confirm import ACTIONS
from display_events import MESSAGE, item
from display_extrude_test import ADJUST, controls
from display_jog_test import STATE
from display_leveling import MENU, PAGE, UI, release
from display_print_test import FIRST, SECOND, TOOL, TOOLS, bits, label, sensors
from display_prompts import DIALOG, prompts
from display_rates_test import value_fixture
from machine import FLASH, require

FLAGS, WINDOW, PENDING, LABEL = 0x2000c898, 0x2000c89c, 0x2000288d, 0x2000aa4c
CHOICE, SAVED, TARGET = UI+108, UI+104, UI+176
SERVICES = {**ADJUST, "dialog_screen": 1, "menu_06": 0, "set_hotend_target": 4}
FORMATS = {FLASH+0x4d4f4: 3, 0x20003ab0: 0, 0x20003ac0: 0}


def caption(m, handle, text, *_):
	if not handle and bytes(m.cpu.mem_read(text, 80)) == b" "*80:
		m.events.append(("blank", 80))
	else:
		label("caption")(m, handle, text)


def screen(pair, result):
	pair.write(0x2000ae38, pack("<IB3x", 763, 0))
	for labels, tool, old, fail in product((0, 1, 2), (0, 1, 2), (1, 28), (0, 1)):
		pair.write(MENU+0x32, 1, 1)
		pair.write(MENU+1, old, 1)
		pair.write(UI+0x1ed, labels, 1)
		pair.write(CHOICE, tool, 1)
		if fail:
			result["button_create"] = 0
		else:
			result.pop("button_create", None)
		pair.call("menu_28")
		require(pair.original.read(PAGE, 1) == 28 and pair.original.read(MENU+0x32, 1) == 1+(old != 28))
		require(sum(t[0] == "button_create" for t in pair.original.events) == 4)
		require(sum(t[0] == "button" for t in pair.original.events) == (4 if labels else 0))
	values = (0, 0x80000000, 1, bits(184.99), bits(185.75), bits(-23.75), bits(5000),
		0x7f800000, 0xff800000, 0x7fc00232)
	for tool, current, desired in product((0, 1), values, values):
		pair.write(CHOICE, tool, 1)
		pair.write((FIRST, SECOND)[tool]+8, pack("<II", current, desired))
		pair.call("menu_28_refresh")
		require(pair.original.read(UI+52+4*tool) == current)


def events(pair, result):
	item(pair, 9, (0, 30, 319, 239), FLASH+0x4cd35, parent=1)
	controls(pair, WINDOW, 4, 4)
	pair.write(LABEL+28, pack("<II", 0x20003ab0, 0x20003ac0))
	for msg, action in product((12, 13, 15, 20, 38, 40, 99), (0, 1, 2)):
		pair.write(MESSAGE, pack("<IHhI", msg, 9, 1, action))
		pair.call("window_deliver", 9, MESSAGE)
		release(pair, "menu_28_event", 1, msg, action)
	for live, count, choice, previous, h, valid in product((0, 1, 4), (1, 2), (0, 1, 2), (0, 1, 2),
			(0, 4, 5), (0, 1)):
		pair.write(STATE, live, 1)
		pair.write(UI+0x1ed, valid, 1)
		pair.write(TOOLS, count, 1)
		pair.write(CHOICE, bytes((choice, previous)))
		pair.write(TOOL+60, bits(195))
		pair.write(SAVED, bits(140.5))
		pair.write(ACTIONS+40, b"\0\0")
		result["window_valid"] = valid
		release(pair, "menu_28_event", h)
		if h == 5:
			require(pair.original.read(TOOL+60) == bits(195 if live else 140.5))
			require(pair.original.read(SAVED) == 0)
			require(pair.original.read(ACTIONS+41, 1) == (live != 0 and count == 2 and previous < 2))
		if h == 4:
			require(pair.original.read(ACTIONS+41, 1) == (count == 2 and choice < 2))


def commands(pair, result):
	values = (0, 0x80000000, 1, bits(-1), bits(0.125), bits(1), bits(184.75), bits(185),
		bits(185.875), bits(186), bits(187), bits(5000), 0x7f800000, 0xff800000, 0x7fc02421)
	for live, busy, h, tool, reading, target in product((0, 1, 4), (0, 1, 2), (2, 3), (0, 1), values,
			(0, 1, 185, 186, 0x80000000, 0xffffffff)):
		pair.write(FLAGS, bytes((0, 0, busy)))
		pair.write(STATE, live, 1)
		pair.write(PENDING, 0, 1)
		pair.write(CHOICE, tool, 1)
		pair.write(TARGET+4*(h-2), target)
		pair.write(TOOL+56, reading)
		result["window_valid"] = tool
		release(pair, "menu_28_event", h)
		e = pair.original.events
		require(pair.original.read(PENDING, 1) == (live != 4 and busy != 1))
		if live == 4:
			require(not e)
		elif busy == 1:
			require(("blank", 80) in e)
		else:
			require(pair.original.read(FLAGS+h-2, 1) == 1)
			require(pair.original.read(MENU+0x34, 1) == 28)
			if target == 185:
				ready = reading in (bits(185), bits(185.875), bits(186), bits(187), bits(5000), 0x7f800000)
				kind = (8 if h == 2 else 14) if ready else (7 if h == 2 else 11)
				require(("dialog_screen", kind) in e)
				require((("set_hotend_target", bits(185), tool, 0, 0) in e) != ready)


def connected(pair):
	pair.reset()
	sensors(pair)
	controls(pair, WINDOW, 4, 4)
	pair.write(0x2000ae38, pack("<IB3x", 437, 0))
	pair.write(TARGET, pack("<II", 190, 210))
	with prompts(pair, {**ADJUST, "set_hotend_target": 4}):
		for h, hot, confirm in ((2, 0, 0), (3, 0, 0), (2, 1, 0), (2, 1, 1), (3, 1, 1)):
			pair.write(DIALOG+2, 0, 1)
			pair.write(MENU+0x32, 1, 1)
			pair.write(MENU+1, 28, 1)
			pair.write(SAVED, bits(105.5))
			pair.write(TOOL+56, pack("<ff", 230 if hot else 40, 170))
			release(pair, "menu_28_event", h)
			require(pair.original.read(DIALOG, 1) == ((8, 14) if hot else (7, 11))[h-2])
			handle = pair.original.read(DIALOG+(12 if confirm else 14), 2)
			require(handle != 0)
			release(pair, "dialog_event", handle)
			require(pair.original.read(DIALOG+2, 1) == (confirm and h == 2))
			require(pair.original.read(TOOL+60) == bits(170 if confirm and h == 2 else 105.5))


def verify(pair):
	pair.reset(Random(0x4d156).randbytes(65536))
	sensors(pair)
	with value_fixture(pair, SERVICES, FORMATS) as result:
		screen(pair, result)
	pair.reset()
	pair.call("desktop_init")
	sensors(pair)
	with value_fixture(pair, SERVICES, FORMATS) as result:
		pair.mock("caption_text", caption)
		events(pair, result)
		commands(pair, result)
	connected(pair)
