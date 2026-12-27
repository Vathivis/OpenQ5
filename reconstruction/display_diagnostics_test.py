"""Check the panel diagnostics with simulated motion, file services and GPIO inputs."""
from contextlib import ExitStack
from itertools import product
from random import Random
from struct import pack

from display_dispatch_test import dispatch, setup
from display_events import MESSAGE, item
from display_jog_test import CALLS
from display_leveling import MENU, PAGE, release
from display_print_test import TOOL, PLATE, bits, draw, sensors
from display_rates_test import value_fixture
from machine import FLASH, require

DIAG, FILE = 0x2000273c, 0x20001cf0
A, C, E = 0x40010800, 0x40011000, 0x40011800
PINS = ((A, 4, 0), (A, 16, 2), (E, 64, 3), (A, 0x8000, 7), (A, 0x1000, 9), (A, 0x800, 11), (C, 16, 12))
SERVICES = {**CALLS, "file_open": 3, "file_write": 4, "file_close": 1, "fat_unlink": 1,
	"font_select": 1, "text_encoding_file": 0, "text_encoding_default": 0, "menu_01": 0}
FORMATS = {FLASH+0x42b88: 3}


def inputs(pair, final):
	values = {A: [], C: [], E: []}
	expected = []
	for index, bits_in in enumerate((final ^ 0x55, final ^ 0x2a, final)):
		for i, (port, mask, offset) in enumerate(PINS):
			bit = bits_in >> i & 1
			values[port].append((0xffff ^ mask) | (mask if bit else 0))
			expected.append(("write", DIAG+offset, 1, bit ^ (index != 1)))
	for port, samples in values.items():
		pair.feed(port+8, samples)
	return expected


def diagnostics(pair, result):
	pair.write(0x2000ae38, pack("<IB3x", 817, 0))
	pair.write(DIAG+0x38, b"Test.tmp\0")
	for mask in range(128):
		payload = bytes(range(1, 1+mask%20))
		pair.write(DIAG+0x50, payload+b"\0")
		pair.write(MENU+0x32, 1, 1)
		pair.write(MENU+1, 30 if mask & 1 else 1, 1)
		result["file_open"] = 4 if mask & 2 else 0
		result["file_close"] = (mask >> 2) & 1
		result["fat_unlink"] = (mask >> 3) & 1
		result["button_create"] = 0 if mask & 16 else 2

		def write(m, file, source, length, done):
			m.events.append(("file_write", file, source, length, done, bytes(m.cpu.mem_read(source, length))))
			m.write(done, length//2 if mask & 32 else length)
			return 5 if mask & 64 else 0

		pair.mock("file_write", write)
		expected = inputs(pair, mask)
		pair.call("menu_30", limit=600000)
		require(pair.original.read(PAGE, 1) == 30 and pair.original.read(MENU+0x32, 1) == 2-(mask & 1))
		e = pair.original.events
		require([t for t in e if t[0] == "write" and DIAG <= t[1] < DIAG+13] == expected)
		require([t[1] for t in e if t[0] == "select_extruder"] == [0, 1, 0, 1])
		require([t[1:5] for t in e if t[0] == "relative_move"] ==
			[(1602, 1997, 8000, 0), (-1602 & 0xffffffff, -1997 & 0xffffffff, -8000 & 0xffffffff, 0),
			*((0, 0, 0, n & 0xffffffff) for n in (2470, -2470)*2)])
		require(e.count(("wait_motion",)) == 3)
		require(("set_hotend_target", bits(50), 0, 0, 0) in e and ("set_hotend_target", bits(50), 1, 0, 0) in e)
		require(("set_bed_target", bits(50), 0) in e and ("set_fan", 255, 1) in e)
		require(("file_open", FILE, DIAG+0x38, 0x12) in e)
		if mask & 2:
			require(not any(t[0] in ("file_write", "file_close", "fat_unlink") for t in e))
		else:
			require(("file_write", FILE, DIAG+0x50, len(payload), DIAG+0x4c, payload) in e)
			require(("file_close", FILE) in e and ("fat_unlink", DIAG+0x38) in e)
		require(("draw", FLASH+(0x42b28 if mask & 2 else 0x42b20), 0, 100) in e)
		require(("draw", FLASH+(0x42b44 if mask & 7 else 0x42b30), 0, 130) in e)
		require(("draw", FLASH+(0x42b68 if mask & 120 else 0x42b58), 0, 170) in e)
		require(e[-1] == ("text_encoding_default",))


def refresh(pair):
	values = (0, bits(-0.0), bits(0.999), bits(25.5), bits(-25.5), bits(5000), 0x7f800000, 0x7fc00000)
	for a, b, c in product(values, repeat=3):
		pair.write(TOOL+56, a)
		pair.write(TOOL+0x100+56, b)
		pair.write(PLATE+8, c)
		pair.call("menu_30_refresh")
		expected = [pair.original.read(DIAG+0x2c+4*i) for i in range(3)]
		require(pair.original.events[2] == ("format", FLASH+0x42b88, *expected))


def events(pair, result):
	item(pair, 9, (240, 135, 318, 238), FLASH+0x42411, parent=1)
	pair.write(DIAG+0x10, pack("<hhh", 9, 0, 2))
	for valid, code, action, handle in product((0, 1), (12, 13, 15, 20, 38, 42, 99), (0, 1, 2), (0, 1, 2, 3)):
		result["window_valid"] = valid
		pair.write(MESSAGE, pack("<IHhI", code, 9, handle, action))
		pair.call("window_deliver", 9, MESSAGE)
		release(pair, "menu_30_event", handle, code, action)
		e = pair.original.events
		back = code == 38 and action == 2 and handle == 2
		require((("menu_01",) in e) == back)
		require((("window_delete", 9) in e) == bool(back and valid))


def verify(pair):
	pair.reset(Random(0x4247e).randbytes(65536))
	setup(pair, 3)
	sensors(pair)
	with value_fixture(pair, SERVICES, FORMATS) as result, dispatch(pair), ExitStack() as stack:
		pair.mock("draw_text_at", draw)
		for m in pair.machines:
			stack.callback(m.cpu.hook_del, m.trace_writes(DIAG, 13))
		diagnostics(pair, result)
		refresh(pair)
	pair.reset()
	pair.call("desktop_init")
	with value_fixture(pair, SERVICES, FORMATS) as result:
		events(pair, result)
