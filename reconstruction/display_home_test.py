"""Check home labels, fan frames, icon reads and the four home keys."""
from itertools import product
from random import Random
from struct import pack
from unittest.mock import patch

from display_assets_test import BUFFER, regions
from display_bus import lcd, DATA, PANEL
from display_events import MESSAGE, item
from display_leveling import MENU, MENU_SERVICES, PAGE, UI, menu_fixture, release
from display_print_test import BED, TOOL, FIRST, SECOND, SIZES, bits, print_fixture, sensors
from display_proportional_test import assets
from display_shapes import DRAW, CLIP
from machine import FLASH, require

HOME, FRAME = 0x2000c9c8, 0x2000ce82
CALLS = {**MENU_SERVICES, "load_image": 2, "gui_image": 3, "format": 4, "font_select": 1}
EVENTS = {"window_default": 1, "window_valid": 1, "window_delete": 1, "text_background": 1,
	**{f"menu_{id:02d}": 0 for id in (2, 4, 12, 31, 32)}}


def captions(pair):
	values = (0, 1, bits(-23.75), bits(22.5), bits(5000), bits(4999.875), 0x7f800000,
		0xff800000, 0x7fc00000, 0xffc00042)
	for count, a, b in product((1, 2, 3), values, values):
		sensors(pair, count)
		pair.write(FIRST+8, a)
		pair.write(SECOND+8, b)
		pair.write(TOOL+56, a)
		pair.call("home_tool_labels")
		draws = sum(e[0] == "draw" for e in pair.original.events)
		require(draws == (2 if count != 2 else 2*(2-(a == bits(5000))-(b == bits(5000)))))
	sensors(pair, 2)
	for bed, value in product((0, 1, 2), values):
		pair.write(BED, bed, 1)
		pair.write(0x200016d8, value)
		pair.call("home_bed_label")
		require(bool(pair.original.events) == (bed == 1))
	for message in (0, 1, 2, 255):
		pair.write(UI+0xf4, message, 1)
		pair.call("home_message")
		require(pair.original.events[-1] == ("draw", pair.original.read(0x2000ab50+4*(message == 1)), 10, 210))
	for value in range(256):
		pair.write(UI+0x71, value, 1)
		pair.call("home_fan_label")
		require(pair.original.events[-1][-2:] == ((227 if value < 10 else 232 if value < 100 else 236), 55))
	for page, command, frame, value in product((1, 3, 255), (0, 1, 255), (0, 1, 126, 127, 254, 255), (0, 55, 255)):
		pair.write(PAGE, page, 1)
		pair.write(0x2000a5d5, 2, 1)
		pair.write(0x2000ce0a, command, 1)
		pair.write(FRAME, frame, 1)
		pair.write(UI+0x71, value, 1)
		pair.call("home_fan_frame")
		require(pair.original.read(FRAME, 1) == (frame+bool(command)) % 256)
		require(any(e[0] == "gui_image" for e in pair.original.events) == bool(command))


def layouts(pair, results):
	for labels, bed, count, value, message, failure in product((0, 1, 2), (0, 1, 2), (1, 2),
			(0, 9, 10, 99, 100, 255), (0, 1), (False, True)):
		sensors(pair, count)
		pair.write(BED, bed, 1)
		pair.write(UI+0x1ed, labels, 1)
		pair.write(UI+0x71, value, 1)
		pair.write(UI+0xf4, message, 1)
		pair.write(MENU, bytes([77])*51)
		if failure:
			results["button_create"] = 0
		else:
			results.pop("button_create", None)
		pair.call("menu_01")
		require(pair.original.read(MENU, 51) == 1)
		require(pair.original.read(PAGE, 1) == 1)
		events = pair.original.events
		require(sum(e[0] == "button" for e in events) == 4*bool(labels))
		require(sum(e[0] == "load_image" for e in events) == 2+(bed == 1))
		require([e[1] for e in events if e[0] == "button_create"] == [0, 80, 160, 240])


def events(pair):
	pair.reset()
	pair.call("desktop_init")
	item(pair, 9, (0, 75, 319, 209), FLASH+0x24f79, parent=1)
	pair.write(HOME, 9, 2)
	with menu_fixture(pair, EVENTS) as result:
		for valid, buttons in product((0, 1), ((2, 3, 4, 5), (0, 0, 0, 0), (3, 3, -1, 0))):
			for i, h in enumerate(buttons):
				pair.write(HOME+4+24*i, h & 65535, 2)
			result["window_valid"] = valid
			for code, action, handle in product((12, 13, 15, 20, 38, 99), (0, 1, 2, 3), (-1, 0, 1, 2, 3, 4, 5)):
				release(pair, "menu_01_event", handle, code, action)
				if code == 38 and action == 2 and handle == 0:
					require(pair.original.events[-1][0] == ("menu_04" if buttons[1] else "menu_02"))
				if action == 2 and code in (15, 38):
					pair.write(MESSAGE, pack("<IHhI", code, 9, handle, action))
					pair.call("window_deliver", 9, MESSAGE)


def fan_image(pair):
	# Send two synthetic icons through lookup, palette selection and the LCD.
	pair.reset()
	pair.write(PANEL, 0x9341, 2)
	pair.write(PAGE, 1, 1)
	pair.write(0x2000ce08, 1, 1)
	pair.write(0x20002818, pack("<4H3I", 4, 2, 8, 16, BUFFER, 0, 0))
	pair.write(CLIP, pack("<4h", 0, 0, 319, 239))
	pair.write(DRAW+0x40, pack("<ii", 1, -2))
	data = {0x8000: b"\2", 0x3000: b"a", 0x3001: b"\0", 0x3002: b"b", 0x3003: b"\0",
		0x7000: pack("<I", 16), 0x7004: pack("<I", 16), 0x2f000: bytes(range(16)), 0x33000: bytes(range(16, 32))}

	def spi(m, dest, address, count, _):
		m.events.append(("spi", address, count))
		require(len(data[address]) == count)
		m.write(dest, data[address])

	with assets(pair, {FLASH+0x2588c: b"a\0", FLASH+0x258c0: b"b\0"}), regions(pair, 1), lcd(pair), \
			print_fixture(pair, {"spi_read": 3, "draw_text_at": 3, "format": 4}):
		pair.mock("spi_read", spi)
		for index in range(4):
			pair.call("home_fan_frame")
			require(pair.original.cpu.mem_read(BUFFER, 16) == data[0x2f000+(index%2)*0x4000])
			require(sum(e[:3] == ("write", DATA, 2) for e in pair.original.events) >= 8)


def verify(pair):
	pair.reset(Random(0x254cc).randbytes(65536))
	pair.write(0x2000ae38, pack("<IB3x", 909, 0))
	with patch.dict(SIZES, {0x25884: 2, 0x254c8: 1, 0x2582c: 1}):
		with print_fixture(pair, CALLS) as result:
			captions(pair)
			layouts(pair, result)
		fan_image(pair)
	events(pair)
