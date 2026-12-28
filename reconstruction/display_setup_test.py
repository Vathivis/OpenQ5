"""Run a panel from bus setup to a level adjustment with synthetic resources."""
from collections import deque
from contextlib import contextmanager, ExitStack
from functools import partial
from struct import pack
from unittest.mock import patch

import unicorn as uc

from display_assets_test import BUFFER
from display_bus import lcd, COMMAND, DATA, PANEL
from display_confirm import ACTIONS, QUEUE, SERIAL
from display_dispatch_test import STEPS
from display_level_point_test import POINT, setup
from display_level_record_test import CELLS, INITIAL, MOTION, mesh_io
from display_level_step_test import motion_io
from display_leveling import MENU, PAGE, UI
from display_mapping import CAL, POSITION, SENT
from display_print_test import bits
from display_proportional_test import assets
from display_samples import TICKS, SR, DR, point
from display_storage_test import obj
from lcd_setup_test import fsmc
from machine import FLASH, REGS, require

WINDOW = 0x2000c27c
STEP, BITMAP = 0x20002800, 0x20002804
ICON_NAMES = (0x562c4, 0x562d8, 0x562ec, 0x56300, 0x56314, 0x56324, 0x56334, 0x56348)
LEVEL_ICONS = (0x552cc, 0x552e4, 0x552fc, 0x55310, 0x55328, 0x5533c, 0x55350, 0x55364)


@contextmanager
def icon_flash(pair, offsets):
	"""Serve one short name and one 2x2 RGB565 tile per directory entry."""
	resources = {}
	files = {0x8000: bytes([len(offsets)])}
	for i, offset in enumerate(offsets):
		key = (65+i).to_bytes()
		resources[FLASH+offset] = key+b"\0"
		files[0x3000+2*i] = key
		files[0x3001+2*i] = b"\0"
		files[0x7000+4*i] = pack("<I", 8)
		files[0x2f000+(i << 14)] = pack("<4H", 0x201+i, 0x3290, 0x7541, 0x20ae)

	def respond(cpu, pc, size, m):
		address, count = [cpu.reg_read(r) for r in REGS[1:3]]
		payload = files[address]
		require(count == len(payload), hex(address), count)
		require(not m.inputs.get(SR) and not m.inputs.get(DR))
		m.events.append(("flash", address, count))
		m.inputs[SR] = deque([2, 1]*(4+count))
		m.inputs[DR] = deque(bytes(4)+payload)

	with ExitStack() as cleanup:
		for m, entry in zip(pair.machines, (FLASH+pair.offsets["q5_spi_read"], pair.entries["q5_spi_read"])):
			h = m.cpu.hook_add(uc.UC_HOOK_CODE, respond, m, entry, entry)
			cleanup.callback(m.cpu.hook_del, h)
		yield resources


def initialize(pair):
	pair.feed(DATA, [0xa55a, 0xffff, 0, 0, 0x93, 0x41])
	with ExitStack() as timeouts:
		for m in pair.machines:
			start = partial(m.cpu.emu_start, timeout=30000000)
			timeouts.enter_context(patch.object(m.cpu, "emu_start", start))
		require(pair.call("gui_init", results=1, limit=0) == 0)
	for m in pair.machines:
		m.cpu.ctl_flush_tb()
	require(pair.original.read(PANEL, 2) == 0x9341)
	require(pair.call("gui_pump", results=1, limit=3000000) == 1)
	pair.write(UI+4, pack("<4I", 0x112233, 0xffeedd, 0x182940, 0xddee11))
	pair.write(UI+0x84, 3, 1)
	pair.write(UI+0x1ed, 1, 1)
	pair.write(MENU+0x32, 255, 1)
	pair.call("widget_ids_init")
	pair.call("language_labels")
	pair.call("menu_defaults")
	pair.call("touch_calibrate", 100, 3290, 100, 2490)
	pair.write(CAL+40, b"\xff"*8)
	pair.write(SENT, b"\xff"*8)
	for address in (BITMAP, 0x2000282c):
		pair.write(address, pack("<4HIII", 2, 2, 4, 16, BUFFER, 0, FLASH+0x73134))


def font_data(pair):
	# A 3x4 synthetic bit pattern per ASCII code. Restrict resource tokens
	# to the two font objects. All glyph data and metrics are in test RAM.
	table, glyphs = 0x20004000, 0x20004100
	pair.write(table, pack("<IIIHHBBB", glyphs, 0, 0, 32, 126, 3, 4, 1))
	pair.write(glyphs, bytes((i*37) & 0xe0 for i in range(95*4)))
	font = pack("<5I4BI", FLASH+0x7282d, FLASH+0x7295f, 0, 0, 0, 4, 4, 1, 1, table)
	return {FLASH+0x691b4: font, FLASH+0x705d0: font}


def caption(pair):
	m = pair.original
	h = m.read(WINDOW+2, 2)
	return m.string(obj(pair, m.read(obj(pair, h)+40, 2)))


def tiles(events):
	# Decode the cursor command before each synthetic pixel group. Neither
	# the UI colors nor any packed coordinate contains these tile markers.
	writes = [e for e in events if e[0] == "write" and e[1] in (COMMAND, DATA)]
	result = []
	for i, (_, address, _, word) in enumerate(writes):
		if address != DATA or not 0x201 <= word < 0x211:
			continue
		cursor = writes[i-7:i]
		require([e[1] for e in cursor] == [COMMAND, DATA, DATA, COMMAND, DATA, DATA, COMMAND])
		require([e[3] for e in cursor[::3]] == [0x2a, 0x2b, 0x2c])
		require([e[3] for e in writes[i+1:i+4]] == [0x3290, 0x7541, 0x20ae])
		x = cursor[1][3]*256+cursor[2][3]
		y = cursor[4][3]*256+cursor[5][3]
		result.append((word-0x201, x, y))
	return sorted(result)


def page(pair):
	setup(pair, 1, 0)
	pair.write(STEPS, pack("<3f", 80, 80, 80))
	pair.write(MOTION+0x3c, pack("<2f", 1/80, 1/80))
	pair.write(STEP, bits(0.05))
	pair.write(UI+0xc1, 1, 1)
	pair.write(SERIAL+16, QUEUE)
	pair.call("level_screen", limit=4000000)
	m = pair.original
	require(m.read(PAGE, 1) == 29 and m.read(MENU, 1) == 29)
	require(pair.call("gui_pump", results=1, limit=5000000) == 1)
	tap(pair, 260, 60)
	require(m.read(QUEUE+96) == 4 and m.cpu.mem_read(QUEUE, 4) == b"G28\n")
	require(m.read(PAGE, 1) == 33 and m.read(MENU+1, 1) == 33)
	require(caption(pair) == b"0.00", caption(pair))
	reads = [e[1] for e in m.events if e[0] == "flash" and e[1] >= 0x2f000]
	require(sorted(reads) == [0x2f000+(i << 14) for i in range(7)], reads)
	require(tiles(m.events) == [(0, 0, 30), (1, 80, 30), (2, 160, 30), (3, 240, 30),
		(4, 0, 135), (5, 240, 135), (6, 80, 135)])


def tap(pair, x, y, action=None):
	m = pair.original
	head = m.read(ACTIONS+40, 1)
	require(head == m.read(ACTIONS+41, 1))
	# Three sample groups establish the raw point, calibrated point and
	# pressed state in turn. The fourth group reports pen-up.
	for i in range(4):
		pair.write(TICKS, m.read(TICKS)+23)
		if i < 3:
			point(pair, 100+10*(240-y), 100+10*x)
		else:
			point(pair, 0, 0)
		pair.call("touch_map")
		require(m.read(POSITION+8, 1) == (i == 2), i)
		if i == 2:
			require(m.read(POSITION) == x and m.read(POSITION+4) == y)
		busy = pair.call("gui_pump", results=1, limit=5000000)
		require(busy == (i >= 2), x, y, i, busy)
		if i < 3 or action is None:
			require(m.read(ACTIONS+41, 1) == head)
	if action is not None:
		require(m.read(ACTIONS+41, 1) == (head+1)%20)
		require(m.read(ACTIONS+head*2, 2) == action)
		pair.call("poll_ui_event")
		require(m.read(ACTIONS+40, 1) == (head+1)%20)


def adjust(pair):
	m = pair.original
	tap(pair, 30, 60, 5008)
	require(m.read(POINT, 1) == 1)
	require([e[0] for e in m.events] == ["queue", "wait", "queue"])
	tap(pair, 180, 60, 5010)
	require(m.events[0][0:4] == ("probe", 0, 0, 4))
	require(caption(pair) == b"0.05")
	tap(pair, 110, 160)
	require(m.read(STEP) == bits(0.1) and (7, 80, 135) in tiles(m.events))
	tap(pair, 260, 60, 5011)
	require(m.events[0][0:4] == ("probe", 0, 0, 0xfffffff8))
	require(caption(pair) == b"-0.05")
	tap(pair, 30, 160, 5012)
	require(caption(pair) == b"0.00")
	require([e[0] for e in m.events] == ["store", "read"])
	expected = list(INITIAL)
	expected[21] -= 4
	require(m.cpu.mem_read(CELLS, 100) == pack("<25i", *expected))
	tap(pair, 110, 60, 5009)
	require(m.read(POINT, 1) == 23)
	require([e[0] for e in m.events] == ["queue", "wait", "queue", "wait", "queue"])


def verify(pair):
	pair.reset()
	with fsmc(pair), lcd(pair), icon_flash(pair, ICON_NAMES+LEVEL_ICONS) as data:
		initialize(pair)
		data.update(font_data(pair))
		data[FLASH+0x56214] = b"-\0"
		data[FLASH+0x5635c] = b"%.2f\0"
		slots = [0x2000aaac, 0x2000ac1c, 0x2000ac34, 0x2000ac38, 0x2000ac3c, 0x2000ac40,
			*range(0x2000acf0, 0x2000ad08, 4), 0x2000ad0c, 0x2000ad10]
		for i, slot in enumerate(slots):
			data[pair.original.read(slot)] = bytes((65+i, 0))
		with assets(pair, data), motion_io(pair), mesh_io(pair):
			page(pair)
			adjust(pair)
			tap(pair, 260, 160)
			require(pair.original.read(PAGE, 1) == 29 and pair.original.read(MENU+0x32, 1) == 0)
