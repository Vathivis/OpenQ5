"""Verify the pin input bounds and the invalid descriptor separately."""
from itertools import product
from pathlib import Path
from struct import unpack

import unicorn as uc
from unicorn import arm_const as arm

from machine import DATA, EXIT, FLASH, REGS, SP, SRAM, require
from thermal_sensor_gaps import REGISTERS, TRACE, observe_unmapped, returned, start, stop, trace_machine

MODES = ("q5_pin_mode", "q5_output_mode")
OUTPUTS = ("q5_pin_write", "q5_write_output")
INPUTS = ("q5_pin_read", "q5_read_input")
CLOCK = 0x40021018
PORTS = 0x40010800
BASE = FLASH + 0x6f684
LEVELS = (0, 1, 2, 0x100, 0x101, 0x7fffffff, 0x80000000, 0xffffffff)
SEEDS = (0, 1, 0x8000, 0x01000000, 0x20202020, 0x5aa5a55a, 0xdeadbeef, 0xffffffff)
UNSET = 0xa5a5a5a5


def descriptors(stock):
	seen = {}
	for pin in range(89):
		port, mask, enable = unpack("<3I", stock.cpu.mem_read(BASE+24*pin, 12))
		require(PORTS <= port <= PORTS+6*0x400 and not (port-PORTS)%0x400)
		require(0 < mask <= 0x8000 and mask.bit_count() == 1)
		require(enable == 4 << ((port-PORTS)//0x400))
		if (port, mask) in seen:
			require((seen[port, mask], pin) in ((71, 87), (70, 88)))
		seen[port, mask] = pin
	require(len(seen) == 87)
	require(unpack("<3I", stock.cpu.mem_read(BASE+89*24, 12)) == (0, 0, 0x20202020))


def trace(fixture, operation, value, reply, mask):
	m, pc = fixture
	m.write(TRACE, b"\xa5"*12)
	m.run(pc, (operation, value, reply, TRACE), REGISTERS, 0, 100, mask)
	require(not m.events)
	return unpack("<III", m.cpu.mem_read(TRACE, 12))


def reject(pair, name, pin, value, mask):
	"""OpenQ5 policy. No port read, clock access, or non-stack RAM write."""
	safe = pair.rewrite
	results = int(name in INPUTS)
	args = (pin,) if results else (pin, value)
	before = safe.cpu.mem_read(SRAM, DATA)
	result = safe.run(pair.entries[name], args, REGISTERS, results, 200, mask)
	require(result == ((0,) if results else ()) and not safe.events, name, pin, value)
	require(safe.cpu.mem_read(SRAM, DATA) == before)
	returned(safe.cpu, mask)


def clocks(pair, fixture, name, mode, initial):
	# A complete stock return with the RCC register in the emulated bank.
	# There is no port access. Both possible masks are zero for this entry.
	mask = (initial ^ mode) & 1
	stock = pair.original
	pair.write(CLOCK, initial)
	stock.write(SP-22, (initial ^ 0x48ff) & 0xffff, 2)
	address, word, result = trace(fixture, 0, mode, initial, mask)
	require(address == CLOCK and result == UNSET and word == initial | 0x20202020)
	stock.run(FLASH+pair.offsets[name], (89, mode), REGISTERS, 0, 400, mask)
	require(stock.events == [("read", CLOCK, 4, initial), ("write", CLOCK, 4, word)])
	require(stock.read(SP-24, 2) == 0)
	returned(stock.cpu, mask)
	reject(pair, name, 89, mode, mask)


def low_access(pair, fixture, accesses, name, value, reply):
	mask = (value ^ reply) & 1
	stock = pair.original
	u = stock.cpu
	reading = name in INPUTS
	address, word, result = trace(fixture, 2 if reading else 1, value, reply, mask)
	if reading:
		pc, event, error = 0x2ab1a, uc.UC_MEM_READ_UNMAPPED, uc.UC_ERR_READ_UNMAPPED
		require(address == 8 and word == reply and result == 0)
	else:
		pc = (0xf3da if name == OUTPUTS[0] else 0x38252)+(0 if value == 1 else 4)
		event, error = uc.UC_MEM_WRITE_UNMAPPED, uc.UC_ERR_WRITE_UNMAPPED
		require(address == (0x10 if value == 1 else 0x14) and word == 0 and result == UNSET)
	start(stock, (89, value), mask)
	require(stop(u, FLASH+pair.offsets[name], error) == FLASH+pc)
	require(accesses == [(pc, event, address, 4, 0)], accesses)
	accesses.clear()
	require(u.reg_read(REGS[0]) == u.reg_read(REGS[1]) == 0)
	require(not stock.events and u.reg_read(arm.UC_ARM_REG_PRIMASK) == mask)
	reject(pair, name, 89, value, mask)

	# No alias, bootloader, or synthetic peripheral is mapped here.
	# To inspect the remaining instructions assume the access completed.
	if reading:
		u.reg_write(REGS[0], reply)
	u.emu_start((FLASH+pc+2) | 1, EXIT, count=20)
	returned(u, mask)
	require(not stock.events and not accesses)
	if reading:
		require(u.reg_read(REGS[0]) == result)


def neighbors(pair):
	# Compare the two real aliases, last real pin, first rejected pin,
	# all remaining byte values and full-width inputs. Only real returns
	# with matching side effects go into the common tally.
	for pin in (70, 71, 87, 88, *range(90, 256), 0x100, 0x159, 0x80000059, 0xffffffff):
		for name in MODES:
			for mode in (0, 1, 2, 3, 4, 5, 6):
				pair.call(name[3:], pin, mode, masked=(pin ^ mode) & 1)
				if pin > 89:
					require(not pair.original.events)
		for name, value in product(OUTPUTS, LEVELS):
			pair.call(name[3:], pin, value, masked=value & 1)
			if pin > 89:
				require(not pair.original.events)
		for name, bits in product(INPUTS, (0, 0x400, 0x800, 0xffffffff)):
			pair.write(PORTS+0x408, bits)
			actual = pair.call(name[3:], pin, results=1, masked=pin & 1)
			expected = bool(bits & (0x400 if pin in (71, 87) else 0x800)) if pin <= 88 else False
			require(actual == expected)
			if pin > 89:
				require(not pair.original.events)


def verify(pair):
	pair.reset()
	descriptors(pair.original)
	fixture = trace_machine(Path(__file__).with_name("thermal_pin_trace.c"), "openq5_missing_pin_trace")
	with observe_unmapped(pair.original.cpu) as accesses:
		modes = (*range(8), 0xff, 0x100, 0xffffffff)
		for name, mode, initial in product(MODES, modes, SEEDS):
			clocks(pair, fixture, name, mode, initial)
			require(not accesses)
		for name, value, reply in product(OUTPUTS+INPUTS, LEVELS, SEEDS):
			low_access(pair, fixture, accesses, name, value, reply)
		for m in pair.machines:
			require(m.cpu.mem_read(SRAM, DATA) == bytes(DATA))
	pair.reset()
	neighbors(pair)
	pair.reset()
	return dict(clocks=len(MODES)*len(modes)*len(SEEDS), missing=len(OUTPUTS+INPUTS)*len(LEVELS)*len(SEEDS))
