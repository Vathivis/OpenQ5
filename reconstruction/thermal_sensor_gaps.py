"""Observe the six zero-length cases without mapping low memory or inventing a table."""
from contextlib import contextmanager
from io import BytesIO
from itertools import product
from pathlib import Path
from struct import pack, unpack

from elftools.elf.elffile import ELFFile
import unicorn as uc
from unicorn import arm_const as arm

import build
from machine import DATA, EXIT, FLASH, Machine, REGS, SP, SRAM, require
from thermal_sensor_test import ABSENT, BED, CHANNELS, FILTERED

TRACE = SRAM+0x100
REGISTERS = [0x53850000+i*0x7d for i in range(13)]
HALFWORDS = (0, 1, 2, 4091, 4092, 4093, 4095, 4096, 0x7fff, 0x8000, 0x8ffd, 0xffff)
# The loads are simulated only after each genuine unmapped read is observed.
REPLIES = ((0, 0), (1, 2), (0x7fff, 0x8000), (0x8000, 0x7fff), (0xffff, 0xffff),
	(0x15a3, 0x67ab), (0x9876, 0xfedc))
INIT_TEMP = 0x7fa15255


def trace_machine(path, symbol):
	"""Compile a freestanding, separate ARM test fixture. It has no application imports."""
	obj, out = (build.OUT / path.with_suffix(ext).name for ext in (".o", ".elf"))
	build.zig("clang", *build.FLAGS, "-c", path, "-o", obj)
	build.zig("ld.lld", "--fatal-warnings", "--entry="+symbol, f"-Ttext={build.CODE:#x}", obj, "-o", out)
	elf = ELFFile(BytesIO(out.read_bytes()))
	names = build.symbols(elf)
	require(set(names) == {symbol})
	sections = {s["sh_addr"]: s.data() for s in elf.iter_sections() if s["sh_flags"] & 2 and s.data_size}
	require(all(build.CODE <= address and address+len(block) < build.IMPORTS for address, block in sections.items()))
	return Machine(sections, {}), names[symbol] & ~1


def start(m, args, mask):
	u = m.cpu
	u.context_restore(m.initial)
	u.reg_write(arm.UC_ARM_REG_SP, SP)
	u.reg_write(arm.UC_ARM_REG_LR, EXIT | 1)
	u.reg_write(arm.UC_ARM_REG_PRIMASK, mask)
	for reg, value in zip(REGS, REGISTERS):
		u.reg_write(reg, value)
	for reg, value in zip(REGS, args):
		u.reg_write(reg, value)
	m.events.clear()


def returned(u, mask):
	require(u.reg_read(arm.UC_ARM_REG_PC) == EXIT and u.reg_read(arm.UC_ARM_REG_SP) == SP)
	require(u.reg_read(arm.UC_ARM_REG_PRIMASK) == mask)
	require([u.reg_read(r) for r in REGS[4:12]] == REGISTERS[4:12])


@contextmanager
def observe_unmapped(u):
	accesses = []

	def invalid(cpu, operation, address, size, value, user):
		accesses.append((cpu.reg_read(arm.UC_ARM_REG_PC)-FLASH, operation, address, size, value))
		return False

	require(all(low >= FLASH+0x8000 for low, _, _ in u.mem_regions()))
	hook = u.hook_add(uc.UC_HOOK_MEM_INVALID, invalid)
	u.ctl_flush_tb()
	try:
		yield accesses
	finally:
		u.hook_del(hook)
		u.ctl_flush_tb()
		require(all(low >= FLASH+0x8000 for low, _, _ in u.mem_regions()))


def stop(u, pc, reason):
	try:
		u.emu_start(pc | 1, EXIT, count=2000)
	except uc.UcError as error:
		require(error.errno == reason, hex(pc), error)
		return u.reg_read(arm.UC_ARM_REG_PC)
	raise AssertionError("Expected stop", hex(pc), reason)


def rows(m):
	# The eleven populated rows are consecutive in flash. The three
	# empty rows have neither a pointer nor a count, for both selectors.
	current = FLASH+0x70c1c
	missing = []
	for row in range(14):
		address = m.read(FLASH+0x30554+4*row)
		length = m.read(FLASH+0x3058c+row, 1)
		if not length:
			require(not address)
			missing.append(row)
		else:
			require(address == current)
			current += 4*length
	require(missing == [4, 5, 6] and current == FLASH+0x71158)
	require(ABSENT == (5, 6, 7, 50, 51, 52))


def signed(n):
	return n if n < 0x8000 else n-0x10000


def trace(fixture, kind, channels, sample, previous, done, mask):
	m, pc = fixture
	m.write(TRACE, pack("<BBhHBBI", kind, channels, signed(sample), previous, done, 255, INIT_TEMP))
	require(m.run(pc, (TRACE,), REGISTERS, 1, 200, mask) == (done,))
	require(not m.events)
	raw, completed, row, temperature = unpack("<HBBI", m.cpu.mem_read(TRACE+4, 8))
	require(completed == done and row == kind-(1 if kind < 50 else 46))
	require(temperature == (0 if done == 2 else INIT_TEMP))
	return raw, row, temperature


def observe(pair, fixture, accesses, kind, channels, sample, replies):
	stock, safe = pair.machines
	u, c = stock.cpu, safe.cpu
	mask = (kind ^ sample ^ channels) & 1
	previous = sample ^ 0xaa55
	slot = (sample+kind) % 3
	pair.write(CHANNELS, channels, 1)
	pair.write(BED+1, bytes([kind, slot]))
	pair.write(BED+4, previous, 2)
	pair.write(BED+8, INIT_TEMP)
	pair.write(FILTERED+2*slot, sample, 2)
	expected = bytearray(u.mem_read(SRAM, DATA))
	start(stock, (BED,), mask)
	start(safe, (BED,), mask)
	pc = FLASH+0x30154
	loads = ((0x30396, 5, 4), (0x3039a, 8, 4)) if kind < 50 else ((0x30428, 9, 4), (0x30430, 4, 2))
	for step, (offset, register, width) in enumerate(loads):
		raw, row, temperature = trace(fixture, kind, channels, sample, previous, step, mask)
		expected[BED-SRAM+4:BED-SRAM+6] = pack("<H", raw)
		require(stop(u, pc, uc.UC_ERR_READ_UNMAPPED) == FLASH+offset)
		require(accesses == [(offset, uc.UC_MEM_READ_UNMAPPED, 2*step, 2, 0)], accesses)
		accesses.clear()
		require(u.reg_read(REGS[0]) == u.reg_read(REGS[2]) == 0)
		require(u.reg_read(REGS[4]) == row and u.reg_read(REGS[6]) == BED)
		require(u.reg_read(REGS[7]) == signed(raw) & 0xffffffff)
		require(u.mem_read(SRAM, DATA) == expected and not stock.events)
		require(u.reg_read(arm.UC_ARM_REG_PRIMASK) == mask and stock.read(BED+8) == temperature)
		if not step:
			# The application stops here independently. Do not resume a
			# rejected C reading, including during the conditional tests.
			fault = stop(c, pair.entries["q5_read_temperature"], uc.UC_ERR_INSN_INVALID)
			require(c.mem_read(fault, 2)[1] == 0xde and not safe.events)
			require(c.mem_read(SRAM, DATA) == expected and c.reg_read(arm.UC_ARM_REG_PRIMASK) == mask)
		# Explicit response to one failed instruction. Keep address zero
		# unmapped, and execute all intervening stock instructions.
		u.reg_write(REGS[register], signed(replies[step]) & 0xffffffff)
		pc = FLASH+offset+width

	raw, row, temperature = trace(fixture, kind, channels, sample, previous, 2, mask)
	u.emu_start(pc | 1, EXIT, count=2000)
	returned(u, mask)
	expected[BED-SRAM+8:BED-SRAM+12] = pack("<I", temperature)
	require(u.mem_read(SRAM, DATA) == expected and not stock.events and not accesses)
	require(c.mem_read(BED+8, 4) == pack("<I", INIT_TEMP))


def check(pair, inputs):
	pair.reset()
	rows(pair.original)
	fixture = trace_machine(Path(__file__).with_name("thermal_curve_trace.c"), "openq5_missing_curve_trace")
	require(all(low >= build.CODE for low, _, _ in pair.rewrite.cpu.mem_regions()))
	total = 0
	with observe_unmapped(pair.original.cpu) as accesses:
		for args in inputs:
			observe(pair, fixture, accesses, *args)
			total += 1
	pair.reset()
	return total


def verify(pair):
	count = check(pair, product(ABSENT, (0, 1, 3), HALFWORDS, REPLIES))
	require(count == 1512)
	# Count ordinary, supported neighbors only in the stock comparison tally.
	for kind, active, sample in product((4, 8, 49, 53), (0, 1, 3), HALFWORDS):
		pair.write(BED+1, bytes([kind, 0]))
		pair.write(CHANNELS, active, 1)
		pair.write(FILTERED, sample, 2)
		pair.write(BED+4, sample ^ 0xaa55, 2)
		pair.write(BED+8, INIT_TEMP)
		pair.call("read_temperature", BED, masked=sample & 1)
	pair.reset()
	return count


def verify_extended(pair):
	# Vary each halfword over its full domain once on each dispatch path.
	# This is a permutation sweep, not the Cartesian product of both words.
	inputs = ((base+i%3, (i >> 1) & 3, (i*5197+47) & 0xffff, (i, (i*131+17) & 0xffff))
		for base in (5, 50) for i in range(65536))
	count = check(pair, inputs)
	require(count == 131072)
	print("Missing curve observations with conditional continuations", count, flush=True)
	return count
