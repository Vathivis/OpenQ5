"""Check grid coordinates, hidden slots, label order, default events and command reads."""
from itertools import product
from random import Random
from struct import pack

from display_confirm import ACTIONS, BUFFER, synthetic_spi
from display_leveling import MENU, MENU_SERVICES, PAGE, UI, menu_fixture, release
from machine import require

WINDOW = {12: 0x2000c038, 13: 0x2000c7ac, 24: 0x20002518, 27: 0x2000bdac, 31: 0x2000c0fc}
RUNTIME = 0x20005600
TOGGLE = 0x2000a540
NEXT = {**MENU_SERVICES, "touch_setup_screen": 0, "window_default": 1, "level_screen": 0, "menu_clear": 0,
	**{f"menu_{i:02d}": 0 for i in (2, 4, 7, 8, 9, 10, 16, 17, 22, 24, 28)}}


def screen(pair, page, old, labels, used):
	pair.write(MENU+0x32, 2, 1)
	pair.write(MENU+2, old, 1)
	pair.write(UI+0x1ed, labels, 1)
	pair.write(WINDOW[page], bytes([used])*196)
	pair.call(f"menu_{page:02d}")
	require(pair.original.read(PAGE, 1) == page)
	require(pair.original.read(MENU+0x32, 1) == 2+(old != page))
	events = pair.original.events
	require(any(e[0] == "set_label" for e in events) == bool(labels))
	return sum(e[0] == "button_create" for e in events)


def layouts(pair):
	with menu_fixture(pair):
		for old, labels, used in product((0, 1), (0, 1, 2), (0, 0x81)):
			for a, b in product((0, 1, 2), repeat=2):
				pair.write(UI+0x9b, a, 1)
				pair.write(UI+0x219, b, 1)
				require(screen(pair, 12, 12*old, labels, used) == 5+(a == 1)+(b == 1)+bool(labels))
			require(screen(pair, 13, 13*old, labels, used) == 5)
			for count in (*range(9), 255):
				pair.write(UI+0x9a, count, 1)
				require(screen(pair, 24, 24*old, labels, used) == 1+(count if count <= 7 else 0))
			for mode in (0, 1, 2, 255):
				pair.write(UI+0xc1, mode, 1)
				require(screen(pair, 31, 31*old, labels, used) == 8-(mode == 2))
		for labels, mode, toggle, active, count in product((0, 1), (0, 1, 2), (0, 1, 2), (0, 1, 2), (*range(7), 255)):
			pair.write(0x20009a24, mode, 1)
			pair.write(TOGGLE, active, 1)
			pair.write(UI+0x9f, toggle, 1)
			pair.write(UI+0xc0, count, 1)
			added = screen(pair, 27, 27, labels, 0x81)
			expected = min(count, 4) if toggle == 1 else count
			require(pair.original.read(UI+0xc0, 1) == expected)
			require(added == 3+(toggle == 1)+(expected if expected < 6 else 0))


def events(pair):
	with menu_fixture(pair, NEXT) as result:
		pair.write(0x20001748, RUNTIME)
		pair.write(RUNTIME, 0x80, 1)
		pair.write(ACTIONS+40, bytes(2))
		for i, window in WINDOW.items():
			name = f"menu_{i:02d}_event"
			pair.write(window, 1, 2)
			for j in range(10):
				pair.write(window+4+j*24, j+2, 2)
			for code, action in ((12, 0), (13, 2), (14, 2), (15, 2), (37, 2), (38, 0), (38, 1), (39, 2)):
				release(pair, name, 2, code, action)
				default = code not in ((15, 38) if i == 31 else (12, 13, 15, 38))
				require(bool(pair.original.events) == default)
			for valid, mode, h in product((0, 1), (0, 1, 2), range(13)):
				result["window_valid"] = valid
				pair.write(UI+0x1ed, valid, 1)
				pair.write(UI+0xc1, mode, 1)
				pair.write(0x2000a4bc, mode, 1)
				pair.write(TOGGLE, mode, 1)
				pair.write(UI+0x68, 0x80000000)
				pair.write(RUNTIME+60, (0, 0x3f800000, 0x7fc01456)[mode])
				reads = (i == 12 and h == 7) or (i == 24 and 2 <= h <= 8) or (i == 27 and 4 <= h <= 8)
				if reads:
					pair.write(BUFFER, bytes([0xcd])*201)
					pair.write(0x200025dc, 0)
					synthetic_spi(pair)
				release(pair, name, h)
				if reads:
					require(pair.original.read(0x200025dc) == BUFFER)
					require(pair.original.cpu.mem_read(BUFFER, 201) == bytes(range(201)))
				if i == 27 and h == 3:
					require(pair.original.read(TOGGLE, 1) == (mode != 1))
				if i == 31 and h == 7 and mode == 0:
					require(pair.original.read(UI+0x68) == 0x80000000)


def command_buffer(pair):
	# A full SPI transfer would hide an incorrect clear of the command buffer.
	def inspect(m, dest, address, count, _):
		m.events.append(("spi", dest, address, count, bytes(m.cpu.mem_read(dest, count))))

	with pair.intercept("spi_read"):
		pair.mock("spi_read", inspect)
		for page, first, count, address in ((12, 5, 1, 0x854), (24, 0, 7, 4), (27, 2, 5, 0x9ec)):
			for i in range(count):
				pair.write(BUFFER, bytes([0xcd])*201)
				release(pair, f"menu_{page:02d}_event", first+i+2)
				before = bytes([0xcd if page == 27 else 0])*201
				require(pair.original.events == [("spi", BUFFER, address+204*i, 201, before)])


def verify(pair):
	pair.reset(Random(0x490ee).randbytes(65536))
	pair.write(0x2000ae38, pack("<IB", 61, 0))
	layouts(pair)
	events(pair)
	command_buffer(pair)
	# Exercise two real screens and return via the live navigation table.
	with menu_fixture(pair, {k: v for k, v in MENU_SERVICES.items() if k != "menu_back"}):
		pair.write(MENU, bytes(60))
		pair.write(UI+0x9a, 7, 1)
		pair.call("menu_31")
		release(pair, "menu_31_event", pair.original.read(WINDOW[31]+0x94, 2))
		require(pair.original.read(PAGE, 1) == 24)
		release(pair, "menu_24_event", pair.original.read(WINDOW[24]+0xac, 2))
		require(pair.original.read(PAGE, 1) == 31 and pair.original.read(MENU+0x32, 1) == 1)
