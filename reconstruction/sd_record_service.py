"""Resume the caller after an explicit command record or M29 response."""
from contextlib import ExitStack
from itertools import product
from struct import unpack

from elftools.elf.elffile import ELFFile
import unicorn as uc

import build
from machine import FLASH, REGS, require
from sd_command_service import resume
from sd_drain import RECORD_SITE, END_SITE, prepare, SERVICES, OUTPUTS
from sd_files import FILE
from sd_main_loop import SCANS, MOVES, WRITING
from sd_scan import PENDING, SLOT

MAIN_RECORD, DRAIN_RECORD = 6, 7
SITES = {MAIN_RECORD: SCANS[1:], DRAIN_RECORD: (RECORD_SITE, END_SITE)}


def record(m, where, original, pc):
	u = m.cpu
	a, b = (u.reg_read(r) for r in REGS[:2])
	if original:
		end = SITES[where].index(pc-FLASH)
		m.boundary_hits[pc-FLASH] += 1
		state, slot = a, u.reg_read(REGS[7 if where == MAIN_RECORD else 4])
		require(end or slot == b)
	else:
		require(a == where)
		state, slot, end = unpack("<3I", u.mem_read(b, 12))
	require(state == FILE and slot == SLOT and m.read(WRITING, 1) and m.read(PENDING, 1))
	require(end == int(bool(m.read(slot, 2) & 2) and m.read(slot+6, 2) == 29))
	m.events.append(("record", where, end, bytes(u.mem_read(slot, 0x5c))))
	return end


def verify(pair):
	def handle(u, pc, size, m):
		original = m is pair.original
		record(m, DRAIN_RECORD, original, pc)
		m.write(WRITING, after, 1)
		resume(m, pc, original)

	with (build.OUT/"compare.elf").open("rb") as stream:
		symbol, = ELFFile(stream).get_section_by_name(".symtab").get_symbol_by_name("openq5_resume")
		adapter = symbol["st_value"] & ~1
	with pair.intercept(*SERVICES, *OUTPUTS), ExitStack() as cleanup:
		for m in pair.machines:
			cleanup.callback(m.cpu.ctl_flush_tb)
			stops = [FLASH+s for s in SITES[DRAIN_RECORD]] if m is pair.original else [adapter]
			for pc in stops:
				h = m.cpu.hook_add(uc.UC_HOOK_CODE, handle, m, pc, pc)
				cleanup.callback(m.cpu.hook_del, h)
			m.cpu.ctl_flush_tb()
		for moves, flags, code, debug, after in product((1, 3), (0, 2, 4, 6, 512), (29, 30, 111), (0, 1, 5), (0, 1)):
			m = prepare(pair, moves, flags, code, debug, 1)
			pair.call("drain_commands", limit=5000000)
			events = [event for event in m.events if event[0] == "record"]
			require(len(events) == 1 and events[0][2] == bool(flags & 2 and code == 29))
			require(not m.read(MOVES) and not m.read(PENDING, 1) and m.read(WRITING, 1) == after)
			require(not any(e[0] in ("dispatch_g", "dispatch_m", "select_extruder") for e in m.events))
			require(m.events[-1] == ("receive", 0, 0) or moves == 3)
