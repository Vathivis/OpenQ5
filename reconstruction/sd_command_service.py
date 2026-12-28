"""Join the ten mapped M-command paths around explicit SD service responses."""
from contextlib import contextmanager, ExitStack
from itertools import product
from struct import unpack

from elftools.elf.elffile import ELFFile
import unicorn as uc
from unicorn import arm_const as arm

import build
from dispatch_m_test import CARD, NAME, PRINT, SERVICES, SITES, SLOT, TEXT, command, setup
from machine import FLASH, REGS, require

CARD_COMMAND = 5
WITH_PATH = (20, 23, 28, 30, 32)
SELECTED = 0x20002268


def request(m, code=None):
	u = m.cpu
	a, b, mode = (u.reg_read(r) for r in REGS[:3])
	if code is None:
		require(a == CARD_COMMAND)
		state, path, mode, code = unpack("<4I", u.mem_read(b, 16))
		require(code in SITES and mode == 0)
		if code not in WITH_PATH:
			require(path == 0)
	else:
		state, path = a, b
		pc = u.reg_read(arm.UC_ARM_REG_PC)-FLASH
		require(pc == SITES[code])
		m.boundary_hits[pc] += 1
		if code == 23:
			require(mode == 0)
		if code == 25:
			require(path == 0)
	require(state == PRINT)
	name = m.string(path) if code in WITH_PATH else None
	if code == 23:
		require(m.string(NAME) == name)
	m.events.append(("card", code, state, name))
	return code, name


def resume(m, pc, original):
	u = m.cpu
	if original:
		# Enter the continuation after the BL. No external code is mapped.
		u.reg_write(REGS[0], 0x3497)
		u.reg_write(arm.UC_ARM_REG_PC, (pc+4) | 1)
	else:
		u.reg_write(REGS[0], 1)
		u.reg_write(arm.UC_ARM_REG_PC, u.reg_read(arm.UC_ARM_REG_LR))


@contextmanager
def replies(pair, response):
	def handle(u, pc, size, data):
		m, code = data
		if code is not None:
			require(size == 4 and pc == FLASH+SITES[code])
		response(m, *request(m, code))
		resume(m, pc, m is pair.original)

	with (build.OUT/"compare.elf").open("rb") as stream:
		symbol, = ELFFile(stream).get_section_by_name(".symtab").get_symbol_by_name("openq5_resume")
		adapter = symbol["st_value"] & ~1
	with ExitStack() as cleanup:
		for m in pair.machines:
			cleanup.callback(m.cpu.ctl_flush_tb)
			stops = [(FLASH+pc, code) for code, pc in SITES.items()] if m is pair.original else [(adapter, None)]
			for pc, code in stops:
				h = m.cpu.hook_add(uc.UC_HOOK_CODE, handle, (m, code), pc, pc)
				cleanup.callback(m.cpu.hook_del, h)
			m.cpu.ctl_flush_tb()
		yield


def verify(pair):
	def response(m, code, name):
		# Change the state the caller inspects, independently of its input.
		# The supplied data describe no particular file service implementation.
		if code == 23 and returned:
			m.write(NAME, b"1:/accepted.gco\0")
		if code in (24, 25):
			m.write(PRINT+0x46d, returned, 1)
		m.write(SLOT+6, 0xffff, 2)

	with pair.intercept(*SERVICES), replies(pair, response):
		for code, status, fields, path, returned in product(SITES, range(4), (0, TEXT),
				(b"test.gco", b"1:/folder/A.GCO", b"0:/job"), (0, 1, 255)):
			setup(pair)
			pair.write(CARD, status, 1)
			pair.write(PRINT+0x46d, int(not returned), 1)
			pair.write(SELECTED, b"previous\0")
			command(pair, code, fields, path=path)
			pair.call("dispatch_m", SLOT, limit=120000)
			m = pair.original
			calls = [e for e in m.events if e[0] == "card"]
			if (code == 20 and status) or (code in (23, 28, 30, 32) and not fields):
				require(not calls and m.read(SLOT+6, 2) == code)
				continue
			expected = path if code in WITH_PATH else None
			if code == 20 and (not fields or path[1:2] != b":"):
				expected = b"1:"
			if code == 23 and b"1:" not in path:
				expected = b"1:/"+path
			require(calls == [("card", code, PRINT, expected)])
			if code == 23:
				require(m.string(SELECTED) == (b"1:/accepted.gco" if returned else expected))
			else:
				require(m.string(SELECTED) == b"previous")
			if code in (24, 25):
				tail = m.events[m.events.index(calls[0])+1:]
				actions = [("menu_clear",), ("print_time_start",), ("menu_03",)] if code == 24 else [
					("menu_clear",), ("print_time_stop",), ("menu_06",)]
				require(tail == (actions if returned else []))
