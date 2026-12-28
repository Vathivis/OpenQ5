"""Verify the command drain, including its two application recording boundaries."""
from contextlib import contextmanager
from copy import copy
from itertools import product

from elftools.elf.elffile import ELFFile
import unicorn as uc
from unicorn import arm_const as arm

import build
from machine import EXIT, FLASH, REGS, SP, require
from sd_browser_start import UI
from sd_files import FILE, POSITION
from sd_main_loop import LAST_ACTIVE, MOVES, SERVICES, WRITING, command, setup
from sd_open import close, opened
from sd_position import ACTIVE, OFFSET, RECORD
from sd_print_link import LINKED, NOTICE, SPEED, initialize
from sd_receiver_retry import same_request
from sd_resume_link import MOVE, OUTPUTS, RECOVERY, mapped_input
from sd_scan import BUFFERED, PENDING, SLOT, WATCHDOG, text

ENTRY, RECORD_SITE, END_SITE = 0x10964, 0x10ac4, 0x10990
TOUCH, HEAT, AUTO, REPORT = 0x20001cd9, 0x2000ce86, 0x2000ce85, 0x200028b5
SLEEP, ELAPSED, WAKE = 0x2000cbad, 0x2000cbd4, 0x2000ce88


@contextmanager
def boundaries(pair):
	m = pair.original
	hits = []

	def stop(cpu, pc, size, data):
		site = pc-FLASH
		require(size == 4 and cpu.reg_read(arm.UC_ARM_REG_SP) == SP-40)
		require(cpu.reg_read(REGS[0]) == FILE and cpu.reg_read(REGS[4]) == SLOT)
		require(m.read(WRITING, 1) and m.read(PENDING, 1))
		end = bool(m.read(SLOT, 2) & 2 and m.read(SLOT+6, 2) == 29)
		require(site == (END_SITE if end else RECORD_SITE))
		if not end:
			require(cpu.reg_read(REGS[1]) == SLOT)
		hits.append(site)
		# End the comparison before the BL. R0 identifies the branch in
		# the two local C views and is ignored for the public void entry.
		cpu.reg_write(REGS[0], 2 if end else 1)
		for index in range(8):
			cpu.reg_write(REGS[4+index], m.read(SP-36+4*index))
		require(m.read(SP-4) == EXIT | 1)
		cpu.reg_write(arm.UC_ARM_REG_SP, SP)
		cpu.reg_write(arm.UC_ARM_REG_PC, EXIT | 1)

	hooks = []
	try:
		for site in (RECORD_SITE, END_SITE):
			hooks.append(m.cpu.hook_add(uc.UC_HOOK_CODE, stop, None, FLASH+site, FLASH+site))
		yield hits
	finally:
		for hook in hooks:
			m.cpu.hook_del(hook)
		m.cpu.ctl_flush_tb()


@contextmanager
def local(pair, offset):
	# A fresh application frame at 0x10994 or at the branch to that block.
	# Nothing is carried through a call outside the application.
	def start(cpu, pc, size, data):
		require(cpu.reg_read(arm.UC_ARM_REG_SP) == SP)
		for index, value in enumerate((SLOT, REPORT, HEAT, WAKE, SLEEP, ELAPSED, UI, MOVES)):
			pair.original.write(SP-36+4*index, cpu.reg_read(REGS[4+index]))
			cpu.reg_write(REGS[4+index], value)
		pair.original.write(SP-4, cpu.reg_read(arm.UC_ARM_REG_LR))
		cpu.reg_write(arm.UC_ARM_REG_SP, SP-40)

	name = "drain_loop" if offset == ENTRY else "drain_after_record"
	with (build.OUT/"compare.elf").open("rb") as stream:
		symbol, = ELFFile(stream).get_section_by_name(".symtab").get_symbol_by_name(name)
		require(symbol["st_info"]["bind"] == "STB_LOCAL")
		address = symbol["st_value"] & ~1
	view = copy(pair)
	view.entries = dict(pair.entries, q5_drain_commands=address)
	view.offsets = dict(pair.offsets, q5_drain_commands=offset)
	cpu = pair.original.cpu
	hook = None
	if offset != ENTRY:
		hook = cpu.hook_add(uc.UC_HOOK_CODE, start, None, FLASH+offset, FLASH+offset)
		cpu.ctl_flush_tb()
	try:
		yield view
	finally:
		if hook is not None:
			cpu.hook_del(hook)
			cpu.ctl_flush_tb()


def run(pair, hits, stop=None, arg=None):
	hits.clear()
	args = () if arg is None else (arg,)
	result = pair.call("drain_commands", *args, results=int(arg is not None), limit=5000000)
	require(hits == ([] if stop is None else [stop]))
	if arg is not None:
		require(result == (None, RECORD_SITE, END_SITE).index(stop))
	return pair.original


def prepare(pair, moves, flags, code, debug, writing=0):
	m = setup(pair)
	pair.write(MOVES, moves)
	if flags is not None:
		command(pair, flags, code, debug)
	pair.write(WRITING, writing, 1)

	def receive(machine, *_):
		left = machine.read(MOVES)
		machine.events.append(("receive", left, machine.read(PENDING, 1)))
		if left:
			machine.write(MOVES, left-1)

	pair.mock("receive_commands", receive)
	return m


def dispatch(pair, hits):
	for flags, code, debug, writing in product((None, 0, 2, 4, 6, 512), (29, 30, 111),
			(0, 1, 4, 16, 21), (0, 1, 255)):
		m = prepare(pair, 1, flags, code, debug, writing)
		stop = None
		if writing and flags is not None:
			stop = END_SITE if flags & 2 and code == 29 else RECORD_SITE
		run(pair, hits, stop)
		require(not m.read(MOVES) and m.read(PENDING, 1) == int(stop is not None))
		if stop or flags is None:
			require(m.events == [("receive", 1, int(flags is not None))])
			continue
		require(m.events[0] == ("receive", 1, 1) and m.events[-1] == ("receive", 0, 0))
		ignored = bool(debug & 16 and (flags & 4 or flags & 2 and code != 111))
		require(m.read(LAST_ACTIVE) == (317 if ignored else 0))
		require((("dispatch_g", SLOT) in m.events) == bool(flags & 4 and not ignored))
		require((("dispatch_m", SLOT) in m.events) == bool(flags & 2 and not flags & 4 and not ignored))
		require((("select_extruder", 2) in m.events) == (flags == 512))
		require((b"Unknown command:" in text(m)) == bool(not flags and debug & 4))
		require((b"Echo:" in text(m)) == bool(debug & 1))
	for flags in (None, 0, 4):
		m = prepare(pair, 0, flags, 29, 1, 1)
		run(pair, hits)
		require(not m.events and m.read(PENDING, 1) == int(flags is not None))


def motion(pair, hits):
	for moves, sleep, wake, heating, report, auto, count in product((1, 4), (0, 1),
			(0, 1), (0, 1), (0, 1, 2), (0, 1), (0, 98, 99, 255)):
		m = prepare(pair, moves, 512, 0, 0)
		pair.write(UI+0x1ee, sleep, 1)
		pair.write(UI+0x1f0, 100)
		pair.write(ELAPSED, 150)
		pair.write(WAKE, wake, 1)
		pair.write(TOUCH, count, 1)
		pair.write(HEAT, heating, 1)
		pair.write(REPORT, report, 1)
		pair.write(AUTO, auto, 1)
		pair.write(0x20002894, 1)
		run(pair, hits)
		require([e[1] for e in m.events if e[0] == "receive"] == list(range(moves, -1, -1)))
		require(m.events.count(("write", WATCHDOG, 4, 0xaaaa)) == moves-1)
		require(("select_extruder", 2) in m.events and not m.read(PENDING, 1))
		require(m.events.count(("wake_display",)) == sleep*wake)
		require(m.events.count(("manage_heaters",)) == heating)
		require(m.events.count(("refresh_screen",)) == heating*(report == 1))
		require(m.events.count(("periodic_temperature_report",)) == heating*(report == 1)*auto)
		require(m.events.count(("transfer_poll",)) == heating)
		require(text(m).count(b"busy:processing") == int(moves > 1))


def recording(pair, hits):
	# Also inspect the private return codes that distinguish the two stops.
	with local(pair, ENTRY) as view:
		for flags, code, writing in product((None, 0, 2, 4, 6), (29, 30), (0, 1, 2)):
			prepare(pair, 1, flags, code, 0, writing)
			stop = None
			if writing and flags is not None:
				stop = END_SITE if flags & 2 and code == 29 else RECORD_SITE
			run(view, hits, stop, 0)
	for site in (RECORD_SITE, END_SITE):
		with local(pair, site+4) as view:
			for debug, buffered, moves in product((0, 1, 5), (0, 1), (0, 1, 3)):
				m = prepare(pair, moves, 2, 29 if site == END_SITE else 30, debug, 1)
				pair.write(BUFFERED, buffered, 1)
				run(view, hits, None, SLOT)
				require(not m.read(PENDING, 1) and text(m).count(b"Echo:") == 2*(debug & 1))
				require(sum(e[0] == "receive" for e in m.events) == max(1, moves))


def card(pair, hits):
	def dispatch_g(m, slot, *_):
		require(slot == SLOT and m.read(slot+8, 2) == 1)
		m.events.append(("dispatch_g", slot))
		m.write(MOVES, 0)

	for clusters, kind, mode in product((1000, 5000, 90000), (0, 2), ("all", "one", "record", "end")):
		first = b"M29" if mode == "end" else MOVE
		lines = first+b"\n"+NOTICE+b"\n"+SPEED+b"\n"
		disk, job, chips = initialize(pair, clusters, kind, 1, 507, lines)
		pair.mock("dispatch_g", dispatch_g)
		pair.write(MOVES, 1)
		pair.write(WRITING, int(mode in ("end", "record")), 1)
		pair.write(FILE+ACTIVE, 2 if mode == "one" else 1, 1)
		stop = {"end": END_SITE, "record": RECORD_SITE}.get(mode)
		m = disk.call(run, hits, stop)
		require(m.read(POSITION) == m.read(FILE+OFFSET))
		require(m.read(PENDING, 1) == int(bool(stop)))
		require(m.events.count(("dispatch_g", SLOT)) == int(not stop))
		require(m.events.count(("dispatch_m", SLOT)) == (2 if mode == "all" else 0))
		if mode == "all":
			require(m.read(POSITION) == len(job) and b"Done printing file" in text(m))
			require(m.read(RECORD, 1) == chips[m][0x44c] == chips[pair.rewrite][0x44c] == 0xa9)
		else:
			require(m.read(POSITION) == 507+len(first)+1 and m.read(RECORD, 1) != 0xa9)
		disk.call(close)
		require(disk.call(opened, RECOVERY) == (4 if mode == "all" else 0))
		if mode != "all":
			disk.call(close)


def verify(pair):
	same_request(pair, (0x105fa, RECORD_SITE))
	same_request(pair, (0x10602, END_SITE))
	with boundaries(pair) as hits:
		with pair.intercept(*SERVICES, *OUTPUTS):
			dispatch(pair, hits)
			motion(pair, hits)
			recording(pair, hits)
		with mapped_input(pair), pair.intercept(*LINKED):
			card(pair, hits)
