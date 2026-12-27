"""Check filament command submission, dialog order, progress and completion."""
from itertools import product
from random import Random
from struct import pack

from display_confirm import SERIAL
from display_extrude_test import ADJUST, controls
from display_filament_test import CHOICE, FLAGS, PENDING, TARGET, WINDOW
from display_images import stack
from display_leveling import MENU, PAGE, UI, menu_fixture, release
from display_print_test import FIRST, TOOL, bits, label, sensors
from display_prompts import DIALOG
from machine import FLASH, require

QUEUE, MODE, START, COUNTER = 0x20005500, 0x2000cb5d, 0x2000cbaf, 0x2000cbdc
FORMATS = {FLASH+0x2d580: b"load", FLASH+0x2d594: b"unload", FLASH+0x26748: b"tool"}
PARAMS = (10, 20, 45, 50)
SERVICES = {"window_valid": 1, "window_delete": 1, "dialog_screen": 1, "text_background": 1,
	"caption_foreground": 2, "caption_background": 2, "caption_text": 2, "format": 4,
	"progress_color": 3, "progress_value": 2}


def format_text(m, out, fmt, a, b):
	extra = stack(m, 1) if fmt == FLASH+0x26748 else ()
	m.events.append(("format", fmt, a, b, *extra))
	data = FORMATS[fmt]+b"\n"
	m.write(out, data+b"\0")
	return len(data)


def setup(pair):
	pair.mock("format", format_text)
	pair.mock("caption_text", label("caption"))
	pair.write(SERIAL+16, QUEUE)
	pair.write(UI+0xa0, pack("<4I", *PARAMS))


def queues(pair):
	pair.reset(Random(0x2d408).randbytes(65536))
	with menu_fixture(pair, {"format": 4}):
		pair.mock("format", format_text)
		pair.write(UI+0xa0, pack("<4I", *PARAMS))
		for port, mode, head, occupied in product((SERIAL, 0x20004600), (0, 1, 2, 3, 255), range(96), (0, 1)):
			pair.write(port+16, QUEUE)
			buf = bytearray(b"_"*96)
			tail = (head-occupied)%96
			pair.write(QUEUE, bytes(buf)+pack("<II", head, tail))
			pair.write(MODE, mode, 1)
			pair.call("queue_filament", port)
			if not occupied and mode in (1, 2):
				fmt = FLASH+(0x2d580 if mode == 1 else 0x2d594)
				require(pair.original.events == [("format", fmt, PARAMS[mode+1], PARAMS[mode-1])])
				for byte in FORMATS[fmt]+b"\n":
					buf[head] = byte
					head = (head+1)%96
			else:
				require(not pair.original.events)
			require(pair.original.cpu.mem_read(QUEUE, 104) == bytes(buf)+pack("<II", head, tail))


def transitions(pair):
	pair.reset()
	sensors(pair)
	with menu_fixture(pair, SERVICES) as result:
		setup(pair)
		for kind, pending, selected, reading in product((*range(22), 255), (0, 1, 2), (0, 1),
				(0, bits(17.25), bits(5000), 0x7f800000, 0x7fc07821)):
			pair.write(PENDING, pending, 1)
			pair.write(DIALOG, kind, 1)
			pair.write(CHOICE, selected, 1)
			pair.write(FIRST+256*selected+8, reading)
			pair.call("dialog_refresh")
			changed = kind in (7, 11) and pending == 1
			require(pair.original.read(PENDING, 1) == (0 if changed else pending))
			require(any(t[0] == "caption" for t in pair.original.events) == changed)
			require(any(t[0] == "progress_value" for t in pair.original.events) == (kind in (9, 13)))
		pair.write(TARGET, pack("<II", 185, 210))
		values = (bits(-1), 0, 1, bits(184.99), bits(185), bits(186), bits(187), bits(209.5),
			bits(210), bits(211), bits(212), 0x7f800000, 0xff800000, 0x7fc01234)
		for flags, current, valid in product(range(64), values, (0, 1)):
			a, b, c, d, e, f = [(flags >> n) & 1 for n in range(6)]
			pair.write(DIALOG, bytes((9, 0, a, b)))
			pair.write(DIALOG+20, 71)
			pair.write(START, bytes((0, d, 0, f)))
			pair.write(FLAGS, bytes((c, e)))
			pair.write(TOOL+56, current)
			pair.write(COUNTER, bytes([77])*8)
			pair.write(QUEUE+96, pack("<II", 93, 93))
			result["window_valid"] = valid
			pair.call("dialog_refresh")
			calls = [v for k, v, *_ in pair.original.events if k == "dialog_screen"]
			require(calls == sorted(calls, key=(9, 13, 8, 10, 12, 14).index))
			require((9 in calls) == bool(a) and (13 in calls) == bool(b))
			require((10 in calls) == bool(d) and (14 in calls) == bool(f))
			require(pair.original.read(DIALOG+20) == (0 if d or f else 71))
			require(sum(t[0] == "format" for t in pair.original.events) == bool(a or b))


def connected(pair, retract):
	pair.reset()
	sensors(pair)
	controls(pair, WINDOW, 4, 4)
	pair.write(0x2000ae38, pack("<IB3x", 407, 0))
	pair.write(TARGET, pack("<II", 185, 210))
	pair.write(MENU+0x32, 1, 1)
	pair.write(MENU+1, 28, 1)
	with menu_fixture(pair, {**ADJUST, "set_hotend_target": 4, "print_time_label": 0}):
		setup(pair)
		release(pair, "menu_28_event", 2+retract)
		require(pair.original.read(PAGE, 1) == 21)
		require(pair.original.read(DIALOG, 1) == (11 if retract else 7))
		pair.call("refresh_screen")
		require(pair.original.read(PENDING, 1) == 0)
		pair.write(TOOL+56, bits(210 if retract else 185))
		pair.call("refresh_screen")
		require(pair.original.read(DIALOG, 1) == (12 if retract else 8))
		release(pair, "dialog_event", pair.original.read(DIALOG+12, 2))
		require(pair.original.read(DIALOG+2+retract, 1) == 1)
		pair.call("refresh_screen")
		require(pair.original.read(DIALOG, 1) == (13 if retract else 9))
		text = b"unload\n" if retract else b"load\n"
		require(pair.original.cpu.mem_read(QUEUE, len(text)) == text)
		require(pair.original.read(START+retract*2, 1) == 1)
		for percent in (0, 1, 49, 99, 100, 101, 0xffffffff):
			pair.write(DIALOG+20, percent)
			pair.call("refresh_screen")
			require(("progress_value", pair.original.read(DIALOG+16, 2), percent) in pair.original.events)
		pair.write(START+retract*2+1, 1, 1)
		pair.call("refresh_screen")
		require(pair.original.read(DIALOG, 1) == (14 if retract else 10))
		require(pair.original.read(MODE, 1) == pair.original.read(DIALOG+20) == 0)


def verify(pair):
	queues(pair)
	transitions(pair)
	for retract in (0, 1):
		connected(pair, retract)
