"""Check print screen updates, the event queue and fractional tool readings."""
from contextlib import contextmanager
from itertools import product
from random import Random
from struct import pack, unpack

from display_confirm import ACTIONS
from display_images import stack
from display_leveling import UI, PAGE, menu_fixture
from machine import FLASH, require

PRINT, TOOLS, BED, ACTIVE = 0x2000c828, 0x2000a4bc, 0x2000a4bd, 0x20001748
SENSORS, BED_TARGET = 0x20001724, 0x200016d8
TOOL, FIRST, SECOND, PLATE = 0x20005000, 0x20005100, 0x20005200, 0x20005300
SIZES = {0x2ea94: 8, 0x2eab0: 2, 0x2e9e4: 1}
SERVICES = {"ui_action": 2, "text_background": 1, "draw_text_at": 3, "format": 4,
	"caption_background": 2, "caption_foreground": 2, "caption_text": 2, "set_label": 2,
	"button_image": 3, "button_bitmap": 5, "progress_value": 2}


def bits(value):
	return unpack("<I", pack("<f", value))[0]


def format_label(m, out, fmt, a, b):
	offset = fmt-FLASH
	count = SIZES[offset]
	args = (a, b)[:count] + stack(m, max(0, count-2))
	m.events.append(("format", offset, args, bytes(m.cpu.mem_read(out, 30))))
	text = b"sample "+str(a).encode()
	m.write(out, text+b"\0")
	return len(text)


def label(name):
	def record(m, handle, text, *_):
		m.events.append((name, handle, m.string(text) if 0x2000f000 <= text < 0x20010000 else text))
	return record


def draw(m, text, x, y, _):
	m.events.append(("draw", m.string(text) if 0x2000f000 <= text < 0x20010000 else text, x, y))


@contextmanager
def print_fixture(pair, services=SERVICES):
	with menu_fixture(pair, services) as result:
		pair.mock("format", format_label)
		pair.mock("draw_text_at", draw)
		pair.mock("set_label", label("button"))
		pair.mock("caption_text", label("caption"))
		yield result


def event_queue(pair):
	for index, action in product(range(20), (0, 100, 0x454, 0x7fff, 0x8000, 0xffff)):
		pair.write(ACTIONS+40, bytes((index, index)))
		pair.call("poll_ui_event")
		require(not pair.original.events)
		pair.call("menu_enqueue", action)
		pair.call("poll_ui_event")
		expected = [] if action == 0xffff else [("ui_action", 0x2000bea0, action | (0xffff0000 if action & 0x8000 else 0))]
		require(pair.original.events == expected)
		require(pair.original.read(ACTIONS+40, 1) == (index+1)%20)


def time_label(pair):
	for hours, minutes, seconds, page in product((0, 1, 101, 65535), (0, 59, 60, 255),
			(0, 1, 59, 60, 127, 128, 255), (0, 3)):
		pair.write(PRINT, pack("<HBB", hours, minutes, seconds))
		pair.write(PRINT+8, 1, 1)
		pair.write(PAGE, page, 1)
		pair.write(0x20001ff8, bits(17.25))
		pair.call("print_time_label")
		if not page or seconds == 1:
			require(not pair.original.events)
		if hours == 65535 and minutes == 59 and seconds == 60:
			require(pair.original.read(PRINT) == 0)
	for z in (0x80000000, bits(-1.25), 0x7f800000, 0xffc12345):
		pair.write(0x20001ff8, z)
		pair.write(PRINT+8, 0x55, 1)
		pair.call("print_time_label")
	for name in ("print_time_start", "print_time_reset", "print_time_stop"):
		pair.call(name)


def sensors(pair, count=2):
	pair.write(TOOLS, count, 1)
	pair.write(BED, 1, 1)
	pair.write(ACTIVE, TOOL)
	pair.write(SENSORS, pack("<III", FIRST, SECOND, PLATE))
	pair.write(TOOL, 1, 1)
	pair.write(TOOL+56, pack("<ff", 19.5, 210.0))
	pair.write(FIRST+8, pack("<ff", 18.5, 200.0))
	pair.write(SECOND+8, pack("<ff", 23.125, 210.0))
	pair.write(PLATE+8, bits(22.25))
	pair.write(BED_TARGET, bits(60.5))


def temperatures(pair):
	cases = (0, 0x80000000, 1, bits(-12.75), bits(23.49), bits(23.5), bits(23.99),
		bits(4999.75), bits(5000), 0x7f800000, 0xff800000, 0x7fc00000, 0xffc00080)
	for count, first, second in product((1, 2), cases, cases):
		sensors(pair, count)
		pair.write(TOOL+56, first)
		pair.write(FIRST+8, first)
		pair.write(SECOND+8, second)
		pair.call("print_tool_labels")
		if first == bits(23.5):
			require(pair.original.read(FIRST+8 if count == 2 else TOOL+56) == bits(24.5))
		if count == 2 and first == second == bits(5000):
			require(len(pair.original.events) == 1)
		pair.write(BED_TARGET, second)
		pair.call("print_bed_label")
	for bed in (0, 2, 255):
		pair.write(BED, bed, 1)
		pair.call("print_bed_label")
		require(not pair.original.events)


def updates(pair):
	for active, previous, value in product((0, 1), (0, 1, 127, 254, 255), (0, 5, 99, 255)):
		pair.write(PRINT+9, previous, 1)
		pair.write(0x2000a5d5, 2, 1)
		pair.write(0x2000ce0a, active, 1)
		pair.write(UI+0x71, value, 1)
		pair.call("print_fan_label")
		require(pair.original.read(PRINT+9, 1) == (previous+active) & 255)
	for size, pos, page, running in product((0, 1, 100, 101, 1000, 0xffffffff),
			(0, 1, 2, 99, 100, 101, 1000, 1009, 1010, 0x80000000, 0xffffffff), (2, 3), (0, 1, 255)):
		pair.write(0x2000953c, pack("<II", size, pos))
		pair.write(PAGE, page, 1)
		pair.write(PRINT+5, running, 1)
		pair.call("print_progress")
		if page == 3 and size == 1000 and pos == 1009 and running:
			require([e[0] for e in pair.original.events] == ["progress_value", "button_image", "button_bitmap"])
			require(not pair.original.read(PRINT+5, 1))


def verify(pair):
	pair.reset(Random(0x2e5f4).randbytes(65536))
	with print_fixture(pair):
		event_queue(pair)
		time_label(pair)
		temperatures(pair)
		updates(pair)
