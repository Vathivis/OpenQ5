"""Check dialog releases within the application, queue bytes and synthetic flash."""
from itertools import product
from random import Random
from struct import pack

from display_leveling import MENU_SERVICES, UI, LEVEL, MENU, PAGE, menu_fixture, release
from display_prompts import DIALOG, SERVICES, prompts
from machine import require

ACTIONS, SERIAL, QUEUE, BUFFER = 0x2000cc90, 0x2000ba5c, 0x20005000, 0x20001974
MIRROR = 0x20009a28
EXTERNAL = {"menu_01": 0, "menu_03": 0, "factory_reset": 0, "settings_store": 1,
	"fat_unlink": 1, "buffer_write": 3, "print_time_reset": 0, "print_time_start": 0,
	"set_flow": 1, "set_speed": 1, "nv_write": 3, "nv_read": 3}


def queues(pair):
	pair.write(SERIAL+16, QUEUE)
	for name, line in (("queue_home", b"G28\n"), ("queue_home_and_zero", b"G28\nG1 Z0\n")):
		for head, tail in product((0, 1, 50, 90, 95), (0, 1, 50, 91, 95)):
			pair.write(QUEUE, bytes(96)+pack("<II", head, tail))
			pair.call(name, SERIAL)
			expected = line[:(tail-head-1)%96]
			require(pair.original.read(QUEUE+96) == (head+len(expected))%96)
			require(bytes(pair.original.read(QUEUE+(head+i)%96, 1) for i in range(len(expected))) == expected)
	for head, tail in product(range(20), repeat=2):
		pair.write(ACTIONS+40, bytes((head, tail)))
		pair.call("menu_enqueue", 0x454)
		require(pair.original.read(ACTIONS+2*tail, 2) == 0x454)


def write_nv(m, address, data, count, _):
	m.events.append(("write_nv", address, count, m.read(data, count)))


def read_nv(m, address, data, count, _):
	m.events.append(("read_nv", address, count))
	m.write(data, bytes(range(count)))


def synthetic_spi(pair):
	# A complete polled q5_spi_read, including the four command bytes.
	pair.write(0x20002888, 0)
	pair.feed(0x40003808, [2, 1]*205)
	pair.feed(0x4000380c, [0]*4+list(range(201)))


def setup(pair):
	pair.write(0x20001748, 0x20005600)
	pair.write(ACTIONS+40, b"\0\0")
	pair.write(SERIAL+16, QUEUE)
	pair.write(QUEUE, bytes(104))
	pair.mock("nv_write", write_nv)
	pair.mock("nv_read", read_nv)


def actions(pair):
	with menu_fixture(pair, {**MENU_SERVICES, **EXTERNAL}) as result:
		setup(pair)
		pair.call("menu_request_restart")
		for kind, handle, valid, active in product((*range(22), 255), (6, 9, 10), (0, 1), (0, 1)):
			# The two confirm paths would branch into the excluded prefix.
			if kind in (1, 2) and handle == 6:
				continue
			pair.write(DIALOG, bytes((kind, active, 0, 0))+pack("<6h", 3, 4, 5, 0, 6, 9))
			pair.write(UI+0xfb, active, 1)
			pair.write(0x20009a24, active, 1)
			pair.write(0x20001cd4, 0x40400000 if active else 0x80000000)
			result["window_valid"] = valid
			if handle == 6 and kind == 17:
				synthetic_spi(pair)
			release(pair, "dialog_event", handle)
			if handle == 6 and kind == 17:
				require(pair.original.read(0x200028a0) == BUFFER)
				require(pair.original.cpu.mem_read(BUFFER, 201) == bytes(range(201)))
			if handle == 9 and kind == 2:
				require(("write_nv", 0x44c, 1, 0xa9) in pair.original.events)
			if handle == 6 and kind == 15:
				require((("write_nv", 0x7c5, 4, 0) in pair.original.events) == bool(active))
			for code, action in ((0x25, 2), (0x26, 1)):
				release(pair, "dialog_event", handle, code, action)
				require(not pair.original.events)


def leveling(pair):
	# Cross real level_screen, level_event, dialog_screen and dialog_event.
	with prompts(pair, {**SERVICES, **EXTERNAL}):
		setup(pair)
		for choose, confirm in product((8, 0xf8, 0xb0, 0x110), (False, True)):
			pair.write(LEVEL, bytes(0x140))
			pair.write(MENU, bytes(60))
			pair.write(UI+0xc1, 1, 1)
			pair.write(0x200028a0, 0)
			pair.write(QUEUE, bytes(104))
			pair.call("level_screen")
			release(pair, "level_event", pair.original.read(LEVEL+choose, 2))
			kind = 17 if choose in (8, 0xf8) else 18
			require(pair.original.read(PAGE, 1) == 21 and pair.original.read(DIALOG, 1) == kind)
			if confirm and kind == 17:
				synthetic_spi(pair)
			release(pair, "dialog_event", pair.original.read(DIALOG+(12 if confirm else 14), 2))
			require(pair.original.read(0x200028a0) == (BUFFER if confirm and kind == 17 else 0))
			require(pair.original.read(QUEUE+96) == (10 if confirm and kind == 18 else 0))
			require(pair.original.events[-1] == ("menu_back",))


def verify(pair):
	pair.reset(Random(0x25960).randbytes(65536))
	queues(pair)
	actions(pair)
	leveling(pair)
