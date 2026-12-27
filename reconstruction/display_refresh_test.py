"""Check the timer dispatch, delayed screen updates and text at the end of a line."""
from itertools import product
from random import Random
from struct import pack

from display_letters import FONT, TEXT, X, ALIGN, text_fixture
from display_leveling import PAGE, UI, menu_fixture
from display_print_test import ACTIVE, PRINT, TOOL, TOOLS, bits, print_fixture, sensors, SERVICES
from display_proportional_test import assets
from machine import FLASH, require

ACTIVITY, LEVEL = 0x200028a8, 0x2000cbb6
UPDATES = (
	"home_bed_label", "menu_33_refresh", "home_tool_labels", "home_fan_frame",
	"home_fan_label", "home_message", "menu_04_refresh", "menu_05_labels",
	"menu_05_progress", "menu_06_refresh", "menu_07_refresh", "menu_08_refresh",
	"menu_09_refresh", "dialog_refresh", "menu_23_refresh", "menu_28_refresh",
	"level_refresh", "menu_30_refresh", "menu_32_tool", "menu_32_bed",
	"menu_34_refresh",
	"network_status", "print_tool_labels", "print_bed_label", "print_progress", "print_fan_label",
	"print_activity", "print_time_label"
)
REFRESH = {**dict.fromkeys(UPDATES, 0), "select_extruder": 1, "text_at_clear": 3}


def select(m, tool, *_):
	m.events.append(("tool", tool, m.read(PAGE+1, 1)))
	m.write(ACTIVE, TOOL+tool*256)


def pages(pair):
	with menu_fixture(pair, REFRESH):
		pair.mock("select_extruder", select)
		for page, flag, pending, mode in product((*range(36), 127, 128, 255), (0, 1, 2, 255),
				(0, 1, 256, 257), (0, 1, 2)):
			pair.write(PAGE-1, bytes((flag, page, 1)))
			pair.write(LEVEL, pending, 2)
			pair.write(UI+0x1d8, mode, 1)
			pair.call("refresh_screen")
			calls = [event[0] for event in pair.original.events]
			require(calls[-1] == "print_time_label")
			if page == 29:
				require(("level_refresh" in calls) == (pending == 1))
			if page == 3:
				require(("print_activity" in calls) == (mode == 1))
				require(("print_tool_labels" in calls) == (flag == 1))
		for count, init, first, second in product((0, 1, 2, 3, 255), (0, 1, 2),
				(-3.75, 0, 0.5, 1.49, 1.5, 10.75), (0, 100.5, 100.99)):
			pair.write(PAGE-1, bytes((2, 1, init)))
			pair.write(ACTIVE, TOOL)
			pair.write(TOOLS, count, 1)
			pair.write(TOOL, 33, 1)
			pair.write(TOOL+256, 42, 1)
			pair.write(TOOL+56, bits(first))
			pair.write(TOOL+256+56, bits(second))
			pair.call("refresh_screen")
			require(pair.original.read(PAGE-1, 1) == 0)
			require(pair.original.read(PAGE+1, 1) == 1)
			tools = [e for e in pair.original.events if e[0] == "tool"]
			require(tools == ([("tool", 1, 1), ("tool", 0, 1)] if count == 2 and init != 1 else []))
			require(pair.original.read(ACTIVE) == TOOL)


def text(pair):
	with menu_fixture(pair, {"clear_area": 4}), text_fixture(pair):
		for align, x, y, height, distance in product((0, 4, 8, 12), (-32768, 0, 128, 32767),
				(-32768, 3, 240, 32767), (0, 1, 19, 255), (0, 12, 255)):
			pair.write(ALIGN, align, 2)
			pair.write(FONT+20, bytes((height, distance)))
			pair.write(X, pack("<hh", x, y))
			pair.call("text_clear_tail")
			event = pair.original.events[-1]
			require(event[0] == "clear_area" and event[3] == 4000)
		pair.write(FONT+20, bytes((11, 12)))
		for align, content, x, y in product((0, 1, 2, 4, 8), (b"", b"A", b"ABC", b"A\nB", b"\x80x"),
				(-13, 0, 51, 305), (-15, 20, 230)):
			pair.write(ALIGN, align, 2)
			pair.write(TEXT, content+b"\0")
			pair.call("text_at_clear", TEXT, x, y)
			require(pair.original.events[-1][0] == "clear_area")
		synthetic = {FLASH+offset: b"Q"*i+b"\0" for i, offset in enumerate((0x49cd0, 0x49cd8, 0x49ce4, 0x49cf0), 1)}
		with assets(pair, synthetic):
			for stage, elapsed in product((0, 1, 2, 3, 4, 255), (0, 999, 1000, 1001, 32768, 65535)):
				pair.write(ACTIVITY, pack("<BxH", stage, elapsed))
				pair.call("print_activity")
				require(sum(e[0] == "clear_area" for e in pair.original.events) == (elapsed >= 1000)*(1+(stage == 1)))
				require(pair.original.read(ACTIVITY+2, 2) == (elapsed if elapsed < 1000 else 0))


def print_page(pair):
	# Keep all print updates and the timer connected to their caller.
	with print_fixture(pair, {**SERVICES, "text_at_clear": 3}):
		for count, mode, flag, progress, elapsed in product((1, 2), (0, 1), (0, 1, 2), (0, 33, 100), (0, 1000)):
			sensors(pair, count)
			pair.write(PAGE-1, bytes((flag, 3)))
			pair.write(PRINT, pack("<HBBxB", 3, 59, 60, 1))
			pair.write(PRINT+8, 59, 1)
			pair.write(UI+0x1d8, mode, 1)
			pair.write(ACTIVITY, pack("<BxH", 1, elapsed))
			pair.write(0x2000953c, pack("<II", 100, progress))
			pair.call("refresh_screen")
			require(pair.original.read(PRINT) == 4)
			require(pair.original.read(PRINT+5, 1) == (progress != 100))


def verify(pair):
	pair.reset(Random(0x2dd78).randbytes(65536))
	pages(pair)
	text(pair)
	print_page(pair)
