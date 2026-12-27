"""Compare nonreturning paths at a specified instruction or debugger request."""
from contextlib import contextmanager

from unicorn import arm_const as arm

from machine import DATA, EXIT, FLASH, REGS, SP, SRAM, require


@contextmanager
def hooks(m):
	handles = []
	try:
		yield handles
	finally:
		for handle in handles:
			m.cpu.hook_del(handle)
		m.cpu.ctl_flush_tb()


def compare_stop(pair, name, args, monitor, masked=0, limit=500):
	"""Use the normal memory and event checks without assuming an ABI return."""
	key = "q5_"+name
	states = []
	require(len(args) <= 4)
	for m, entry in zip(pair.machines, (FLASH+pair.offsets[key], pair.entries[key])):
		cpu = m.cpu
		cpu.context_restore(m.initial)
		m.events.clear()
		cpu.reg_write(arm.UC_ARM_REG_SP, SP)
		cpu.reg_write(arm.UC_ARM_REG_LR, EXIT | 1)
		cpu.reg_write(arm.UC_ARM_REG_PRIMASK, masked)
		for index, reg in enumerate(REGS):
			value = args[index] if index < len(args) else 0x94100000 + 41 * index
			cpu.reg_write(reg, value & 0xffffffff)
		with hooks(m) as handles:
			check = monitor(m, entry, handles)
			cpu.ctl_flush_tb()
			cpu.emu_start(entry | 1, EXIT, count=limit)
			require(cpu.reg_read(arm.UC_ARM_REG_PC) != EXIT, "Unexpected return", key)
			check()
		require(not any(m.inputs.values()), "Missing register reads", key)
		m.inputs.clear()
		states.append((cpu.reg_read(arm.UC_ARM_REG_PRIMASK), m.events[:], cpu.mem_read(SRAM, DATA)))
	require(states[0] == states[1], "Different terminal state", key)
	pair.counts[key] += 1
