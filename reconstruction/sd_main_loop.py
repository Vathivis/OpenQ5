"""Stop each stock application section before its first external transfer."""
from contextlib import contextmanager
from copy import copy
from itertools import product
from struct import pack

from elftools.elf.elffile import ELFFile
import unicorn as uc
from unicorn import arm_const as arm

import build
from machine import EXIT, FLASH, REGS, SP, require
from sd_browser_start import PAGE, UI, mock_calls
from sd_card import reg
from sd_files import FILE
from sd_loop_queue import BUFFER, CURSOR, PROBE_CURSOR, POINT, queue, pending
from sd_names import NAME_SERVICES
from sd_open import opened, read, close
from sd_position import ACTIVE, AXES, BED, CONFIG, CURRENT, FIRST, OFFSET, SECOND, floating
from sd_print_inputs import CALLS, CLOCKS, PA, PAUSE, STATE
from sd_resume_file import fixture, load
from sd_scan import BUFFERED, DEBUG, PENDING, SLOT, WATCHDOG, output, text
from sd_streams import blank

SCANS = (0x10478, 0x105fa, 0x10602)
SAVED_Z, TIME, PAUSED, WRITING = 0x20001cdc, 0x2000c828, 0x20002026, FILE+0x46e
MOVES, LAST_ACTIVE, TICKS = 0x20000ce0, 0x20000cc4, 0x2000ce74
SERVICES = dict(CALLS, menu_03=0, menu_06=0, receive_commands=0, touch_map=0, gui_pump=0,
	poll_ui_event=0, dispatch_g=1, dispatch_m=1, select_extruder=1, transfer_poll=0,
	manage_heaters=0, periodic_temperature_report=0, refresh_screen=0, wake_display=0)


@contextmanager
def boundaries(pair):
	m = pair.original
	hits = []

	def stop(cpu, pc, size, data):
		site = pc-FLASH
		require(size == 4 and cpu.reg_read(REGS[0]) == FILE)
		require(cpu.reg_read(arm.UC_ARM_REG_SP) == SP-200)
		if site != SCANS[0]:
			require(cpu.reg_read(REGS[7]) == SLOT and m.read(WRITING, 1))
			if site == SCANS[1]:
				require(cpu.reg_read(REGS[1]) == SLOT)
			else:
				require(m.read(SLOT, 2) & 2 and m.read(SLOT+6, 2) == 29)
		hits.append(site)
		# Compare the stop selected by the C section. Never execute this BL.
		cpu.reg_write(REGS[0], SCANS.index(site))
		for i in range(8):
			cpu.reg_write(REGS[4+i], m.read(SP-36+4*i))
		require(m.read(SP-4) == EXIT | 1)
		cpu.reg_write(arm.UC_ARM_REG_SP, SP)
		cpu.reg_write(arm.UC_ARM_REG_PC, EXIT | 1)

	hooks = []
	try:
		for site in SCANS:
			hooks.append(m.cpu.hook_add(uc.UC_HOOK_CODE, stop, None, FLASH+site, FLASH+site))
		yield hits
	finally:
		for hook in hooks:
			m.cpu.hook_del(hook)


@contextmanager
def section(pair, offset, local):
	# A fresh frame at an interior application block. No state comes from
	# execution of an external call. R7 selects the pending command.
	def start(cpu, pc, size, data):
		require(cpu.reg_read(arm.UC_ARM_REG_SP) == SP)
		base = (0x200028b5, UI, 0x20001ccc, SLOT, 0x2000cbad, 0x2000cbd4, 0x2000ce88, FILE)
		for i, value in enumerate(base):
			pair.original.write(SP-36+4*i, cpu.reg_read(REGS[4+i]))
			cpu.reg_write(REGS[4+i], value)
		pair.original.write(SP-4, cpu.reg_read(arm.UC_ARM_REG_LR))
		cpu.reg_write(arm.UC_ARM_REG_SP, SP-200)

	with (build.OUT/"compare.elf").open("rb") as stream:
		symbol, = ELFFile(stream).get_section_by_name(".symtab").get_symbol_by_name(local)
		require(symbol["st_info"]["bind"] == "STB_LOCAL")
		address = symbol["st_value"] & ~1
	view = copy(pair)
	view.entries = dict(pair.entries, q5_main_loop=address)
	view.offsets = dict(pair.offsets, q5_main_loop=offset)
	hook = pair.original.cpu.hook_add(uc.UC_HOOK_CODE, start, None, FLASH+offset, FLASH+offset)
	try:
		yield view
	finally:
		pair.original.cpu.hook_del(hook)


def setup(pair, reset=True):
	if reset:
		pair.reset()
	m = pair.original
	queue(pair, 92)
	for cursor in (CURSOR, PROBE_CURSOR):
		pair.write(cursor, BUFFER)
	pair.write(UI+4, pack("<II", 0x1234, 0xabcdef))
	pair.write(UI+0x1e1, 1, 1)
	pair.write(TICKS, 317)
	pair.write(FILE+ACTIVE, 1, 1)
	pair.write(TIME+5, 1, 1)
	reg(pair, PA, 20)

	def receive(machine):
		if machine.read(MOVES) and machine.events.count(("receive_commands",)) > 1:
			machine.write(MOVES, machine.read(MOVES)-1)

	mock_calls(pair, SERVICES, {"receive_commands": receive})
	output(pair)
	return m


def run(pair, hits, stop=0, *args):
	hits.clear()
	pair.call("main_loop", *args, results=int(pair.offsets["q5_main_loop"] != 0x10354), limit=5000000)
	require(hits == [SCANS[stop]], hits, stop)


def entry(pair, hits):
	for screen, enable, selection, menu, pause in product((1, 3), (0, 1, 2), range(7), (0, 1, 2), (0, 1, 2)):
		m = setup(pair)
		pair.write(PAGE, screen, 1)
		pair.write(UI+0xf4, bytes([enable]+[1 if i >= selection else 2 for i in range(6)]))
		pair.write(CLOCKS, menu, 1)
		pair.write(PAUSE, pause, 1)
		pair.write(0x200027e8, 0x80, 1)
		run(pair, hits)
		visible = screen == enable == 1
		require(m.events[0][0:2] == ("write", WATCHDOG))
		require(m.read(FILE+ACTIVE, 1) == int(not visible))
		draw = [e for e in m.events if e[0] == "draw_text_at"]
		require(draw == ([("draw_text_at", 0x08078628+12*selection, 232, 210)] if visible and selection < 6 else []))
		require((("menu_03",) in m.events) == (menu == 1) and m.read(CLOCKS, 1) == (0 if menu == 1 else menu))
		require((("menu_06",) in m.events) == (pause == 1) and m.read(TIME+5, 1) == int(pause != 1))
		require(m.read(0x200027e8, 1) == 0x80+(pause == 1) and m.read(PAUSE, 1) == (0 if pause == 1 else pause))

	# Carry a PA2 pause directly into the print time and menu code.
	m = setup(pair)
	pair.write(STATE, 1, 1)
	pair.write(UI+0x93, 1, 1)
	pair.write(CLOCKS+24, 1000)
	pair.write(POINT, 2, 1)
	reg(pair, PA, 0)
	run(pair, hits)
	require(m.read(CLOCKS+1, 1) == 1 and not m.read(PAUSE, 1) and ("menu_06",) in m.events)
	require(pending(m).startswith(b"G91\n"))


def command(pair, flags, code, debug):
	pair.write(PENDING, 1, 1)
	pair.write(SLOT, pack("<5H", flags, 0, 77, code, 1))
	pair.write(SLOT+0x58, 2, 1)
	pair.write(DEBUG, debug, 1)


def dispatch(pair, hits):
	for flags, code, debug, writing in product((0, 2, 4, 6, 512, 514), (29, 30, 111), (0, 1, 4, 16, 21), (0, 1, 2)):
		m = setup(pair)
		command(pair, flags, code, debug)
		pair.write(WRITING, writing, 1)
		pair.write(BUFFERED, debug & 1, 1)
		target = 2 if flags & 2 and code == 29 else 1
		run(pair, hits, target if writing else 0)
		require(m.read(PENDING, 1) == bool(writing))
		if writing:
			require(("transfer_poll",) not in m.events)
			continue
		ignored = bool(debug & 16 and (flags & 4 or flags & 2 and code != 111))
		require(m.read(LAST_ACTIVE) == (317 if ignored else 0))
		require((("dispatch_g", SLOT) in m.events) == bool(flags & 4 and not ignored))
		require((("dispatch_m", SLOT) in m.events) == bool(flags & 2 and not flags & 4 and not ignored))
		require((("select_extruder", 2) in m.events) == (flags == 512))
		require((b"Unknown command:" in text(m)) == bool(not flags and debug & 4))
		require((b"Echo:" in text(m)) == bool(debug & 1))
	for blocked in (0, 1, 2, 3):
		m = setup(pair)
		pair.write(PAUSED, blocked, 1)
		pair.write(0x20002894, 1)
		pair.write(BUFFER, b"M105;\0")
		run(pair, hits)
		require((("receive_commands",) in m.events) == (not blocked & 1))
		require((b"busy:paused" in text(m)) == bool(blocked & 1))
		require(pending(m) == b"M105\n")


def waits(pair, hits):
	for moves, sleep, wake, heating, report in product((1, 3), (0, 1), (0, 1), (0, 1), (0, 1, 2)):
		m = setup(pair)
		command(pair, 512, 0, 0)
		pair.write(MOVES, moves)
		pair.write(UI+0x1ee, sleep, 1)
		pair.write(UI+0x1f0, 100)
		pair.write(0x2000cbd4, 150)
		pair.write(0x2000ce88, wake, 1)
		pair.write(0x20001cd9, 99, 1)
		pair.write(0x2000ce85, bytes([report & 1, heating]))
		pair.write(0x200028b5, 1 if report < 2 else 2, 1)
		run(pair, hits)
		require(m.events.count(("receive_commands",)) == moves+1 and not m.read(MOVES))
		require(("select_extruder", 2) in m.events and m.events.count(("wake_display",)) == sleep*wake)
		require(m.events.count(("manage_heaters",)) == heating)
		require(m.events.count(("periodic_temperature_report",)) == heating*(report == 1))


def recording(pair, hits):
	for flags, debug, buffered in product((2, 4, 512, 0x20f), (0, 1, 5), (0, 1)):
		m = setup(pair)
		command(pair, flags, 29, debug)
		pair.write(BUFFERED, buffered, 1)
		run(pair, hits, 0, SLOT)
		require(not m.read(PENDING, 1) and text(m).count(b"Echo:") == 2*(debug & 1))


def recovery_state(pair, tools, z, position):
	setup(pair, False)
	pair.write(STATE, 1, 1)
	pair.write(CONFIG+0x74, tools, 1)
	pair.write(FILE+OFFSET, position & 0xffffffff)
	pair.write(FIRST, 1, 1)
	pair.write(FIRST+12, floating(212.5))
	pair.write(SECOND+12, floating(45))
	pair.write(BED+12, floating(56.75))
	pair.write(0x2000202a, 140, 1)
	pair.write(TIME, pack("<HB", 14, 59))
	pair.write(CURRENT+8, floating(z))
	pair.write(0x200020c4, floating(2700))


def recovery(pair, hits):
	for kind, tools, old, number in product((1, 2, 3), (0, 1, 2, 255), (None, b"old", b"!"*120), (12345, -1)):
		m = fixture(pair, old, kind)
		if old is None:
			blank(pair, kind, 1)
		recovery_state(pair, tools, -2.75, number)
		run(pair, hits)
		require(m.read(SAVED_Z) == floating(-2.75))
		require(any(e[0] == "write" and len(e) == 5 for e in m.events))
		expected = b"P:%d|T0:212.50|" % number
		if tools != 1:
			expected += b"T1:45.00|"
		expected += b"B:56.75|FanSp:140|h:14|m:59|Z:-2.75|F:2700.00|C:1|"
		expected = expected.ljust(100, b"\0")+(old or b"")[100:]
		require(opened(pair, b"1:/REC.TXT") == 0)
		read(pair, expected, 128)
		close(pair)
		run(pair, hits)
		require(not any(len(e) == 5 and e[0] == "write" for e in m.events))
		if tools in (1, 2) and number >= 0:
			pair.write(FIRST, 0, 1)
			load(pair)
			pair.call("resume_position", FILE)
			require(m.read(FIRST, 1) == 1 and m.read(FILE+OFFSET) == number)
			require(m.read(AXES+8) == floating(-2.75) and m.read(AXES+16) == floating(2700))
			require(m.read(FIRST+12) == floating(212) and m.read(BED+12) == floating(56))

	for fail in (("read", 74), ("read", 76), ("write", 76), ("write", 74)):
		m = fixture(pair, b"old", fail=fail)
		recovery_state(pair, 2, 1.5, 70000)
		run(pair, hits)
		require(any(e[0] == fail[0] and e[2] == fail[1] for e in m.events))
		require(m.read(SAVED_Z) == floating(1.5))
		run(pair, hits)
		require(not any(e[0] in ("read", "write") and e[1] < 0x40000000 for e in m.events))

	# Signed zero compares equal. An ordinary change is ignored outside state 1.
	for state, current, previous in product((0, 1, 2, 3), (0, 0x80000000, 0x3f800000), (0, 0x80000000)):
		m = fixture(pair, b"old")
		recovery_state(pair, 1, 0, 10)
		pair.write(STATE, state, 1)
		pair.write(CURRENT+8, current)
		pair.write(SAVED_Z, previous)
		run(pair, hits)
		changed = state == 1 and current == 0x3f800000
		require(m.read(SAVED_Z) == (current if changed else previous))


def verify(pair):
	with boundaries(pair) as hits, pair.intercept(*SERVICES, "buffer_write", "serial_byte"):
		entry(pair, hits)
		with section(pair, 0x1047c, "loop_after_scan") as view:
			dispatch(view, hits)
			waits(view, hits)
			with pair.intercept(*NAME_SERVICES, "nv_read", "nv_write"):
				recovery(view, hits)
		# 0x105fe is the application branch to the common tail at 0x10606.
		for offset in (0x105fe, 0x10606):
			with section(pair, offset, "loop_after_record") as view:
				recording(view, hits)
