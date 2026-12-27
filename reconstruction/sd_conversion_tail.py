"""Isolate the flag-dependent entries and confirm their four real callers."""
from random import Random

import unicorn as uc
from unicorn import arm_const as arm

from machine import FLASH, REGS, require
from numeric_arithmetic import bits, words
from sd_position import floating

FLOAT, DOUBLE, ZERO = 0x24edc, 0x381a8, 1 << 30


def direct(pair, values, rng):
	def flags(cpu, pc, size, data):
		zero = cpu.reg_read(REGS[1 if pc == FLASH+FLOAT else 2])
		before = cpu.reg_read(arm.UC_ARM_REG_APSR)
		cpu.reg_write(arm.UC_ARM_REG_APSR, (before & ~ZERO) | (zero << 30))

	cpu = pair.original.cpu
	hooks = [cpu.hook_add(uc.UC_HOOK_CODE, flags, None, FLASH+s, FLASH+s) for s in (FLOAT, DOUBLE)]
	try:
		for value in values:
			high = rng.getrandbits(32)
			for zero in (0, 1):
				a = pair.call("uint_float_tail", value, zero, results=1)
				b = pair.call("uint_double_tail", value, high, zero, results=2)
				require(a == (value if zero else floating(value or 0.25)))
				require(b == ((value, high) if zero else words(bits(value or 0.25))))
	finally:
		for h in hooks:
			cpu.hook_del(h)


def callers(pair, values):
	hits = []

	def observe(cpu, pc, size, data):
		value = cpu.reg_read(REGS[0])
		zero = bool(cpu.reg_read(arm.UC_ARM_REG_APSR) & ZERO)
		require(zero == (value == 0))
		if zero and pc == FLASH+DOUBLE:
			require(cpu.reg_read(REGS[1]) == 0)
		hits.append((pc-FLASH, value))

	cpu = pair.original.cpu
	hooks = [cpu.hook_add(uc.UC_HOOK_CODE, observe, None, FLASH+s, FLASH+s) for s in (FLOAT, DOUBLE)]
	try:
		for raw in values:
			for name, value in (("uint", raw), ("int", raw if raw < 1 << 31 else raw-(1 << 32))):
				hits.clear()
				require(pair.call(name+"_to_float", raw, results=1) == floating(value))
				require(pair.call(name+"_to_double", raw, results=2) == words(bits(value)))
				require(hits == [(FLOAT, abs(value)), (DOUBLE, abs(value))])
	finally:
		for h in hooks:
			cpu.hook_del(h)


def verify(pair):
	pair.reset()
	rng = Random(0x24edc)
	values = {0, 1, 2, 3, 0x80000000, 0x7fffffff, 0xffffffff, 0x7fc00001}
	for bit in range(32):
		for step in (-1, 0, 1):
			values.add((1 << bit)+step)
			if bit >= 24:
				# Halfway between adjacent float values with even and odd low bits.
				for parity in (1, 3):
					values.add((1 << bit)+(parity << (bit-24))+step)
	edges = sorted(values)
	values.update(rng.getrandbits(32) for i in range(768))
	direct(pair, sorted(values), rng)
	callers(pair, edges)
