"""Check the print page, display at end of file and drawing in translated coordinates."""
from itertools import product
from random import Random
from struct import pack
from unittest.mock import patch

from display_bus import lcd, DATA, PANEL
from display_events import MESSAGE, item
from display_letters import text_fixture
from display_leveling import MENU, PAGE, UI, menu_fixture, release
from display_print_test import BED, PRINT, SIZES, sensors, print_fixture
from display_prompts import SERVICES
from display_shapes import DRAW, CLIP
from machine import FLASH, require

PAGE_CALLS = {**SERVICES, "progress_text_color": 3, "progress_font": 2, "text_encoding_file": 0,
	"text_encoding_default": 0, "font_select": 1}
EVENTS = {"text_foreground": 1, "gui_frame": 4, "gui_fill": 4, "text_background": 1,
	"window_valid": 1, "window_delete": 1, "file_close": 1, "menu_01": 0, "menu_05": 0, "window_default": 1}


def screen(pair):
	pair.reset(Random(0x2e1ae).randbytes(65536))
	pair.write(0x2000ae38, pack("<IB3x", 811, 0))
	pair.write(0x2000ae04, 0x20003a80)
	with patch.dict(SIZES, {0x2e86c: 1}), print_fixture(pair, PAGE_CALLS) as result:
		for theme, labels, count, bed, failure, seconds in product((0, 1, 2), (0, 1, 255),
				(1, 2), (0, 1), (False, True), (0, 59, 128, 255)):
			sensors(pair, count)
			pair.write(BED, bed, 1)
			pair.write(UI, theme, 1)
			pair.write(UI+0x1ed, labels, 1)
			pair.write(MENU, bytes([0x45])*51)
			pair.write(PRINT, pack("<HBB", 135, 23, seconds))
			pair.write(PRINT+5, 0, 1)
			for kind in ("window", "progress", "button", "caption"):
				if failure:
					result[kind+"_create"] = 0
				else:
					result.pop(kind+"_create", None)
			pair.call("menu_03")
			require(pair.original.read(MENU, 51) == 3 and pair.original.read(PAGE, 1) == 3)
			require(pair.original.read(PRINT+5, 1) == 1)
			events = pair.original.events
			require(sum(e[0] == "button_create" for e in events) == 4)
			require(sum(e[0] == "button_background" for e in events) == 6+2*(theme != 1))
			require(any(e[0] == "button" and e[2] == 0x20003a80 for e in events) == bool(labels))


def events(pair):
	pair.reset()
	pair.call("desktop_init")
	item(pair, 9, (0, 30, 319, 239), FLASH+0x2e0e1, parent=1)
	pair.write(PRINT+10, 9, 2)
	pair.write(PRINT+16, 0xfff0, 2)
	with menu_fixture(pair, EVENTS) as result:
		for code, action, handle in product((0, 12, 13, 15, 20, 38, 99), (1, 2), (-16, 0, 16)):
			for route in ("menu_03_event", "window_send", "window_deliver"):
				pair.write(MESSAGE, pack("<IHhI", code, 9, handle, action))
				args = (MESSAGE,) if route == "menu_03_event" else (9, MESSAGE)
				pair.call(route, *args)
				if code == 15:
					require([e[0] for e in pair.original.events] ==
						["text_foreground", "gui_frame", "text_foreground", "gui_fill"])
		for valid, close, state, total, position in product((0, 1), (0, 3, 255), (0, 1, 2, 255),
				(0, 100, 0xffffffff), (0, 55, 100, 130, 0xffffffff)):
			result.update(window_valid=valid, file_close=close)
			pair.write(UI+0xf4, 17, 1)
			pair.write(UI+0xfb, pack("<BH", state, 0xabcd))
			pair.write(0x2000953c, pack("<II", total, position))
			release(pair, "menu_03_event", -16)
			e = pair.original.events
			require(e[-1][0] == ("menu_01" if total == position else "menu_05"))
			require((("file_close", 0x200090e0) in e) == (total == position))
			require(pair.original.read(UI+0xf4, 1) == (0 if state == 1 and total == position else 17))
			require(pair.original.read(MENU+0x34, 1) == 3)


def rectangles(pair):
	pair.reset()
	calls = {"draw_hline": 3, "draw_vline": 3, "draw_fill": 4}
	with menu_fixture(pair, calls), text_fixture(pair) as (_, passes):
		for x, y, pen, count, (w, h) in product((-65000, -3, 0, 60000), (-33, 55),
				(0, 1, 2, 3, 255), (0, 1, 3), ((-1, -2), (0, 0), (1, 1), (100, 20))):
			pair.write(DRAW+0x40, pack("<ii", x, y))
			pair.write(DRAW+0x14, pen, 1)
			passes[0] = count
			for name in ("gui_frame", "gui_fill"):
				pair.call(name, 3, 9, 3+w, 9+h)
				require(sum(e[0] in calls for e in pair.original.events) == count*(4 if name == "gui_frame" else 1))
	pair.reset()
	with lcd(pair), text_fixture(pair):
		pair.write(PANEL, 0x9341, 2)
		pair.write(DRAW+0x14, 1, 1)
		pair.write(CLIP, pack("<4h", 0, 0, 26, 15))
		pair.write(UI+12, 0x33aa77)
		release(pair, "menu_03_event", 0, code=15)
		require(any(e[:3] == ("write", DATA, 2) for e in pair.original.events))


def verify(pair):
	screen(pair)
	events(pair)
	rectangles(pair)
