"""Trace the actual font and GPIO users of the bytes after the last descriptor."""
from contextlib import contextmanager

import unicorn as uc
from unicorn import arm_const as arm

from machine import DATA, EXIT, FLASH, REGS, SRAM, require
from thermal_data_layout import GLYPHS
from thermal_pin_gaps import CLOCK, INPUTS, MODES, OUTPUTS
from thermal_sensor_gaps import observe_unmapped, returned, start, stop

BITMAP = 0x4f1a4
FONT = 0x705d0
RENDER = 0x7282c
SCREEN = 0x2000cb14
LOADS = {
	"q5_pin_mode": ((0xf358, 0), (0xf35e, 8), (0xf364, 4)),
	"q5_output_mode": ((0x381d2, 0), (0x381d8, 8), (0x381de, 4)),
	"q5_pin_write": ((0xf3d4, 4), (0xf3d6, 0)),
	"q5_write_output": ((0x3824c, 4), (0x3824e, 0)),
	"q5_pin_read": ((0xf3f6, 4), (0xf3f8, 0)),
	"q5_read_input": ((0x3826c, 4), (0x3826e, 0)),
}


def glyphs(m):
	# Reach the bitmap call with the original code, stopping before
	# any pixel operations. Read its argument from the outgoing frame.
	u = m.cpu
	m.write(SCREEN+0x18, FLASH+FONT)
	addresses = {}
	for ch in range(32, 127):
		start(m, (ch,), ch & 1)
		u.emu_start((FLASH+RENDER) | 1, FLASH+BITMAP, count=500)
		require(u.reg_read(arm.UC_ARM_REG_PC) == FLASH+BITMAP and not m.events)
		sp = u.reg_read(arm.UC_ARM_REG_SP)
		require(tuple(u.reg_read(reg) for reg in REGS[:4]) == (0, 0, 6, 8))
		require(m.read(sp+12) == 1)
		addresses[ch] = m.read(sp+16)
		require(addresses[ch] == FLASH+GLYPHS+(ch-32)*8)
	return addresses


@contextmanager
def observe_words(u, first, watch):
	trace = []

	def record(cpu, operation, address, width, value, user):
		trace.append((cpu.reg_read(arm.UC_ARM_REG_PC)-FLASH, address-first, width))

	if not watch:
		yield trace
		return
	hook = u.hook_add(uc.UC_HOOK_MEM_READ, record, None, first, first+23)
	u.ctl_flush_tb()
	try:
		yield trace
	finally:
		u.hook_del(hook)
		u.ctl_flush_tb()


def pin_path(m, name, entry, value, addresses, watch):
	u = m.cpu
	first = addresses[32]
	m.write(SRAM, bytes(65536))
	m.write(CLOCK, 0x40810101)
	start(m, (89, value), value & 1)
	with observe_unmapped(u) as hits, observe_words(u, first, watch) as trace:
		if name in MODES:
			u.emu_start((FLASH+entry) | 1, EXIT, count=500)
			returned(u, value & 1)
			require(not hits)
			require(m.events == [("read", CLOCK, 4, 0x40810101),
				("write", CLOCK, 4, 0x40810101 | m.read(addresses[33]))])
		elif name in INPUTS:
			stop(u, FLASH+entry, uc.UC_ERR_READ_UNMAPPED)
			require(hits == [(0x2ab1a, uc.UC_MEM_READ_UNMAPPED, 8, 4, 0)] and not m.events)
		else:
			stop(u, FLASH+entry, uc.UC_ERR_WRITE_UNMAPPED)
			pc = LOADS[name][-1][0]+(4 if value == 1 else 8)
			require(hits == [(pc, uc.UC_MEM_WRITE_UNMAPPED, 16 if value == 1 else 20, 4, 0)])
			require(not m.events)
	require(u.mem_read(SRAM, DATA) == bytes(DATA))
	if watch:
		require(trace == [(pc, at, 4) for pc, at in LOADS[name]], name, trace)
	return (hits, tuple(m.events), tuple(u.reg_read(r) for r in REGS), u.mem_read(SRAM+DATA, 4096))


def verify_evidence(pair):
	pair.reset()
	m = pair.original
	addresses = glyphs(m)
	require(m.read(addresses[32], 8) == 0 and m.read(addresses[33]) == 0x20202020)
	cases = 0
	for name in MODES+INPUTS+OUTPUTS:
		for value in ((0, 1, 6, 7) if name in MODES else (0,) if name in INPUTS else (0, 1, 2)):
			args = m, name, pair.offsets[name], value, addresses
			require(pin_path(*args, False) == pin_path(*args, True))
			cases += 1
	pair.reset()
	return dict(glyphs=len(addresses), pins=cases, repeated_with_trace=cases)
