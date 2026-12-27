"""Check both print option screens, progress, pause requests and resume events."""
from itertools import product
from random import Random
from struct import pack

from display_confirm import ACTIONS
from display_dispatch_test import dispatch, FLAGS
from display_events import MESSAGE, item
from display_jog_test import page_fixture
from display_leveling import MENU, PAGE, UI, menu_fixture, release
from display_print_test import BED, TOOL, PRINT, bits, sensors
from display_print_page_test import PAGE_CALLS
from machine import FLASH, require

RUN, PAUSE, REQUEST = 0x2000c4f8, 0x2000c3c4, 0x2000c89a
FIRST = {5: RUN+8, 6: PAUSE+12}
FILE_ACTIVE, PRINT_STATE, COUNTS = 0x2000954c, 0x20009a24, 0x2000953c
FORMATS = {start+delta: count for start in (0x4b958, 0x26ea0)
	for delta, count in ((0, 2), (16, 1), (24, 2), (40, 1))}
EVENTS = {"text_foreground": 1, "gui_frame": 4, "gui_fill": 4, "text_background": 1,
	"window_valid": 1, "window_delete": 1, "dialog_screen": 1, "window_default": 1,
	**{f"menu_{id:02d}": 0 for id in (3, 4, 5, 6, 7, 9, 27, 28)}}


def labels(pair):
	for tools, bed, current, other, fan in product((1, 2), (0, 1, 2), (-10.9, 0, 199.75, 5000),
			(20.5, 235.75), (0, 99, 255)):
		sensors(pair, tools)
		pair.write(BED, bed, 1)
		pair.write(TOOL+56, bits(current))
		pair.write(UI+56, bits(other))
		pair.write(UI+0x71, fan, 1)
		pair.write(0x2000a5d5, 2, 1)
		pair.write(0x2000ce0a, 255-fan, 1)
		for page, fn in ((5, "menu_05_labels"), (6, "menu_06_refresh")):
			pair.call(fn)
			e = [e for e in pair.original.events if e[0] == "format"]
			require(len(e) == 2 and e[1][-1] == (fan if page == 5 else 255-fan))
			if tools == 2:
				require(e[1][2] == (int(current if page == 5 else other) & 0xffffffff))


def progress(pair):
	for total, pos, menu in product((0, 1, 99, 100, 10000, 0x7fffffff, 0xffffffff),
			(0, 1, 99, 100, 105, 10001, 0x7fffffff, 0x80000000, 0xffffffff), (3, 5, 6, 255)):
		pair.write(PAGE, menu, 1)
		pair.write(COUNTS, pack("<II", total, pos))
		pair.call("menu_05_progress")
		if menu != 5 or not pos:
			require(not pair.original.events)


def layouts(pair, results):
	for page, old, labels, count, bed, pos, total, failure in product((5, 6), (0, 1), (0, 1, 2),
			(1, 2), (0, 1), (0, 55, 100), (0, 100), (False, True)):
		sensors(pair, count)
		pair.write(BED, bed, 1)
		pair.write(COUNTS, pack("<II", total, pos))
		pair.write(MENU+0x32, 1, 1)
		pair.write(MENU+1, page if old else 3, 1)
		pair.write(UI+0x1ed, labels, 1)
		if failure:
			results["button_create"] = 0
		else:
			results.pop("button_create", None)
		pair.call(f"menu_{page:02d}")
		e = pair.original.events
		require(sum(t[0] == "button_create" for t in e) == 6)
		require(sum(t[0] == "button" for t in e) == 6*bool(labels))
		require(pair.original.read(PAGE, 1) == page)
		require(pair.original.read(MENU+0x32, 1) == 2-old)
		if page == 6 and pos and total:
			require(e[-1][0] == "progress_value")


def keys(pair):
	for page in (5, 6):
		pair.write(RUN if page == 5 else PAUSE+2, 9, 2)
		for index in range(6):
			pair.write(FIRST[page]+index*24, index+2, 2)


def events(pair):
	pair.reset()
	keys(pair)
	with menu_fixture(pair, EVENTS) as result:
		for page, count, active, state, h, action, valid in product((5, 6), (1, 2), (0, 1, 255),
				(0, 2, 4), range(9), (0, 2), (0, 1)):
			result["window_valid"] = valid
			sensors(pair, count)
			pair.write(FILE_ACTIVE, active, 1)
			pair.write(PRINT_STATE, state, 1)
			pair.write(PRINT+5, page == 5, 1)
			pair.write(PAUSE, page == 6, 1)
			pair.write(REQUEST, 0, 1)
			pair.write(ACTIONS+40, b"\0\0")
			pair.write(MENU+0x34, 0, 1)
			pair.write(UI+0x6d, 0xfd, 1)
			release(pair, f"menu_{page:02d}_event", h, action=action)
			pause = page == 5 and ((h == 2 and active) or (h == 7 and state != 2))
			resume = page == 6 and h == 2 and not active
			if action == 2 and (pause or resume):
				require(pair.original.read(ACTIONS, 2) == (1015 if resume else 1014))
				require(pair.original.read(ACTIONS+41, 1) == 1)
			else:
				require(pair.original.read(ACTIONS+41, 1) == 0)
			if action == 2 and h == 2 and page == 5:
				require(pair.original.read(PRINT+5, 1) == 0)
			if action == 2 and h == 7:
				require(pair.original.read(MENU+0x34, 1) == 6)
		for page, code in product((5, 6), (0, 12, 13, 15, 20, 99)):
			release(pair, f"menu_{page:02d}_event", 3, code=code)
			if code == 15:
				require(pair.original.events[1] == ("gui_frame", 75+page, page-5, 237, 108-page))


def pause_resume(pair):
	pair.reset()
	pair.call("desktop_init")
	keys(pair)
	with menu_fixture(pair, EVENTS), dispatch(pair):
		for page, callback, active, mask in ((5, 0x4b1f4, 1, 1), (6, 0x26754, 0, 3)):
			item(pair, 9, (0, 30, 319, 239), FLASH+callback+1, parent=1)
			pair.write(MESSAGE, pack("<IHhI", 38, 9, 2, 2))
			pair.write(FILE_ACTIVE, active, 1)
			pair.call("window_deliver", 9, MESSAGE)
			require(pair.original.events[-1][0] == ("menu_06" if page == 5 else "menu_05"))
			pair.call("poll_ui_event")
			require(pair.original.read(FLAGS, 1) == mask)
			require(pair.original.read(PRINT+5, 1) == (page == 6))
			require(pair.original.read(PAUSE, 1) == (page == 5))


def verify(pair):
	pair.reset(Random(0x4b3ee).randbytes(65536))
	with page_fixture(pair, PAGE_CALLS, FORMATS) as result:
		labels(pair)
		progress(pair)
		layouts(pair, result)
	events(pair)
	pause_resume(pair)
