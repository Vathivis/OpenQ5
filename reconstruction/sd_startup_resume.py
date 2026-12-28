"""Independent main section from the resume-file call to the first loop request."""
from copy import copy
from itertools import product
from struct import pack

from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB
import unicorn as uc
from unicorn import arm_const as arm

from machine import FLASH, REGS, SP, require
from sd_browser_start import UI
from sd_files import FILE, POSITION
from sd_main_loop import TIME
from sd_open import CFG, close, read
from sd_position import MOUNTED, OFFSET, RECORD
from sd_reopen import SELECTED
from sd_resume_link import GOOD, MOVE, SKIP, TRAILER, mapped_input, prepare
from sd_scan import WATCHDOG
from sd_startup_link import MIRROR
from terminal import compare_stop

START, STOP = 0x22c36, 0x10478
CLOCKS, PULSE = 0x2000cba4, 0x42240198
PORT_C = 0x40011000
DISPLAYS = ("language_labels", "menu_clear", "menu_30")


def main_section(pair):
	# Locate calls in this build's ELF. Check the incoming register and
	# stack layout instead of depending on absolute linked addresses.
	md = Cs(CS_ARCH_ARM, CS_MODE_MCLASS | CS_MODE_THUMB)
	base = pair.entries["q5_main"]
	begin = pair.entries["q5_load_resume_file"]
	last = pair.entries["q5_main_loop"]
	body = []
	first = None
	for pc, size, op, args in md.disasm_lite(bytes(pair.rewrite.cpu.mem_read(base, 0x400)), base):
		if op == "bl" and int(args[1:], 0) == begin:
			first = pc
		if first is not None:
			body.append((op, args))
		if op == "bl" and int(args[1:], 0) == last:
			end = pc+size
			break
	else:
		raise AssertionError("Missing linked main loop call")
	require(first is not None and ("ldr", "r0, [sp]") in body and ("strb", "r5, [r4]") in body)
	require(("ldrb.w", "r0, [r6, #0x162]") in body, "Review main live registers")
	view = copy(pair)
	view.entries = dict(pair.entries, q5_main=first)
	view.offsets = dict(pair.offsets, q5_main=START)
	return view, end


def run(pair, end):
	def monitor(m, entry, handles):
		cpu = m.cpu
		stock = m is pair.original
		if stock:
			# The earlier application stages are not resumed. These are
			# the live inputs at the BL to load_resume_file.
			cpu.reg_write(arm.UC_ARM_REG_SP, SP-40)
			for index, value in ((6, MIRROR), (7, 0), (8, UI), (10, PORT_C)):
				cpu.reg_write(REGS[index], value)
			stop = FLASH+STOP
		else:
			cpu.reg_write(arm.UC_ARM_REG_SP, SP-64)
			cpu.reg_write(REGS[5], 1)
			cpu.reg_write(REGS[6], UI+0x8a)
			m.write(SP-64, PORT_C)
			stop = end

		def boundary(cpu, pc, size, data):
			if stock:
				require(size == 4 and cpu.reg_read(REGS[0]) == FILE)
				require(cpu.reg_read(arm.UC_ARM_REG_SP) == SP-240)
			else:
				require(cpu.reg_read(arm.UC_ARM_REG_SP) == SP-64)
			cpu.emu_stop()

		def check():
			require(cpu.reg_read(arm.UC_ARM_REG_PC) == stop)
			require(not m.read(CLOCKS+9, 1) and not m.read(CLOCKS+0x30))
			require([e[3] for e in m.events if e[:2] == ("write", PULSE)] == [1, 0])
			require(("write", WATCHDOG, 4, 0xaaaa) in m.events)

		handles.append(cpu.hook_add(uc.UC_HOOK_CODE, boundary, None, stop, stop))
		return check

	compare_stop(pair, "main", (), monitor, limit=5000000)


def display(pair):
	def screen(name):
		def action(m, arg, *_):
			m.events.append(("display", name, arg if name == "dialog_screen" else None,
				m.read(RECORD, 1), m.read(TIME, 2), m.read(TIME+2, 1)))
		return action

	for name in (*DISPLAYS, "menu_01", "menu_06", "dialog_screen"):
		pair.mock(name, screen(name))


def verify(pair):
	view, end = main_section(pair)
	with mapped_input(pair), pair.intercept(*DISPLAYS):
		for clusters, kind, mode, state in product((1000, 5000, 90000), (0, 2), (0, 1, 2),
				("idle", "done", "saved", "scan", "missing", "unmounted", "eof")):
			recovery = state in ("scan", "missing", "unmounted", "eof")
			marker = {"saved": 0xa7, "done": 0xa9}.get(state, 0)
			path = b"1:/MISSING.GCO" if state == "missing" else CFG
			lines = SKIP + (b"G1 X1\n" if state == "eof" else MOVE+TRAILER)
			disk, job, chips = prepare(view, clusters, kind, 1, 509, lines, marker, recovery, path=path)
			display(view)
			view.write(FILE+MOUNTED, int(state != "unmounted"), 1)
			view.write(UI+0x1ec, mode, 1)
			view.write(CLOCKS+9, 0x59, 1)
			view.write(CLOCKS+0x30, 0x12345678)
			view.write(TIME, pack("<HB", 2, 3))
			disk.call(run, end)
			m = pair.original
			log = [e for e in m.events if e[0] == "display"]
			selected = state in ("saved", "scan")
			unavailable = state in ("missing", "unmounted")
			screen = "menu_06" if selected else ("dialog_screen" if unavailable else "menu_01")
			want = ["language_labels", screen]+(["menu_clear", "menu_30"] if mode == 1 else [])
			require([e[1] for e in log] == want)
			require(log[0][3] == (0xa8 if recovery else marker))
			require(log[1][2] == (2 if unavailable else None))
			require(log[1][3] == (0xa9 if state == "eof" else log[0][3]))
			require(log[1][4:] == ((14, 59) if recovery else ((0, 0) if selected else (2, 3))))
			require(m.read(CLOCKS+1, 1) == int(selected or recovery))
			require(chips[m] == chips[pair.rewrite])
			if selected:
				restart = 509 + (len(SKIP) if state == "scan" else 0)
				require(m.string(SELECTED) == CFG and m.read(POSITION) == m.read(FILE+OFFSET) == restart)
				if recovery:
					require(tuple(m.read(0x200020ec+i) for i in (0, 4, 12)) == GOOD)
				disk.call(read, job[restart:], 1024)
			if m.read(FILE):
				disk.call(close)
