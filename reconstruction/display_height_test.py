"""Check Z steps, the 30 mm threshold and the two serial commands in emulator RAM."""
from itertools import product
from random import Random
from struct import pack

from display_confirm import ACTIONS, QUEUE, SERIAL
from display_dispatch_test import dispatch, setup
from display_events import MESSAGE, item
from display_jog_test import CALLS
from display_leveling import MENU, PAGE, UI, release
from display_points_test import VALUES
from display_print_test import bits
from display_rates_test import value_fixture
from machine import FLASH, require

HOMING, WINDOW, STEP, POSITION = 0x2000c72c, 0x2000c72e, UI+0x214, 0x20001ff8
COMMAND = b"M251\nG28\n"
FORMATS = {FLASH+0x55c00: 0, FLASH+0x55c0c: 2}
HEIGHT_SERVICES = {k: v for k, v in CALLS.items() if k != "menu_34"}
HEIGHT_SERVICES["dialog_screen"] = 1
STEPS = (*VALUES, bits(-1), bits(1), bits(-0.1), bits(-0.05)-1, bits(-0.05)+1, bits(-0.0))
HEIGHTS = (*VALUES, bits(30)-1, bits(30), bits(30)+1, bits(31), bits(-100))


def queues(pair):
	pair.reset()
	for port, head, free in product((SERIAL, 0x20005600), range(96), (*range(11), 95)):
		pair.write(port+16, QUEUE)
		tail = (head+free+1)%96
		buf = bytearray(b"_"*96)
		pair.write(QUEUE, bytes(buf)+pack("<II", head, tail))
		pair.call("queue_level_home", port)
		for byte in COMMAND[:free]:
			buf[head] = byte
			head = (head+1)%96
		require(pair.original.cpu.mem_read(QUEUE, 104) == bytes(buf)+pack("<II", head, tail))


def screens(pair, result):
	pair.write(0x2000ae38, pack("<IB3x", 723, 0))
	for labels, step, old, fail in product((0, 1, 2), STEPS, (1, 34), (0, 1)):
		pair.write(UI+0x1ed, labels, 1)
		pair.write(STEP, step)
		pair.write(MENU+0x32, 1, 1)
		pair.write(MENU+1, old, 1)
		if fail:
			result["button_create"] = 0
		else:
			result.pop("button_create", None)
		pair.call("menu_34")
		require(pair.original.read(PAGE, 1) == 34 and pair.original.read(MENU+0x32, 1) == 1+(old != 34))
		e = pair.original.events
		require(sum(t[0] == "button_create" for t in e) == 5)
		require(sum(t[0] == "button" for t in e) == (5 if labels else 0))
		require(sum(t[0] == "caption_foreground" for t in e) == 4)
	for value in HEIGHTS:
		pair.write(POSITION, value)
		pair.call("menu_34_refresh")


def controls(pair):
	item(pair, 9, (0, 30, 319, 239), FLASH+0x55429, parent=1)
	pair.write(WINDOW, pack("<3h", 9, 20, 21))
	for i in range(5):
		pair.write(HOMING+8+24*i, 2+i, 2)
	pair.write(ACTIONS+40, b"\0\0")
	pair.write(SERIAL+16, QUEUE)


def events(pair, result):
	controls(pair)
	for code, action, handle in product((12, 13, 15, 20, 38, 40, 99), (0, 1, 2), range(8)):
		pair.write(MESSAGE, pack("<IHhI", code, 9, handle, action))
		pair.call("window_deliver", 9, MESSAGE)
		release(pair, "menu_34_event", handle, code, action)
	for step, labels, h in product(STEPS, (0, 1, 2), (2, 3, 4, 5)):
		pair.write(UI+0x1ed, labels, 1)
		pair.write(STEP, step)
		pair.write(HOMING, b"\0\0")
		pair.write(ACTIONS+40, b"\0\0")
		release(pair, "menu_34_event", h)
		if h in (2, 3):
			require(pair.original.read(STEP) == ((step & 0x7fffffff) | ((h-2) << 31)))
			require(pair.original.read(ACTIONS, 2) == 5004+h-2)
			require(pair.original.read(HOMING+1, 1) == 1)
		if h == 4:
			require(pair.original.read(STEP) == bits(0.1 if step & 0x7fffffff == bits(0.05) else 0.05))
		if h == 5:
			require(pair.original.read(MENU+0x34, 1) == 34)
	for value, busy, edited, valid in product(HEIGHTS, (0, 1, 2, 255), (0, 1, 2, 255), (0, 1)):
		pair.write(HOMING, bytes((busy, edited)))
		pair.write(POSITION, value)
		pair.write(QUEUE, bytes(104))
		result["window_valid"] = valid
		release(pair, "menu_34_event", 6)
		if bits(30) <= value <= 0x7f800000:
			require(("dialog_screen", 20) in pair.original.events)
		elif busy == 1:
			require(("dialog_screen", 19) in pair.original.events)
		elif edited == 1:
			require(pair.original.read(HOMING, 2) == 1)
			require(pair.original.cpu.mem_read(QUEUE, len(COMMAND)) == COMMAND)
		else:
			require(not pair.original.events)


def connected(pair):
	pair.reset()
	setup(pair, 3)
	controls(pair)
	with value_fixture(pair, HEIGHT_SERVICES, FORMATS), dispatch(pair):
		for step, h in product((0.05, 0.1, 1.0), (2, 3)):
			pair.write(STEP, bits(step))
			release(pair, "menu_34_event", h)
			pair.call("poll_ui_event")
			count = int(400*step)*(1 if h == 2 else -1)
			require(pair.original.events[0][:5] == ("relative_move", 0, 0, count & 0xffffffff, 0))


def verify(pair):
	queues(pair)
	pair.reset(Random(0x556d0).randbytes(65536))
	with value_fixture(pair, HEIGHT_SERVICES, FORMATS) as result:
		screens(pair, result)
	pair.reset()
	pair.call("desktop_init")
	with value_fixture(pair, HEIGHT_SERVICES, FORMATS) as result:
		events(pair, result)
	connected(pair)
