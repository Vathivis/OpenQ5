"""Exercise the linked reset vector without the stock startup tables."""
from hashlib import sha256
from io import BytesIO
from random import Random
from struct import pack, unpack_from

from elftools.elf.elffile import ELFFile
import unicorn as uc
from unicorn import arm_const as arm

import build
from default_irq_test import SLOTS
from machine import DATA, FLASH, Machine, REGS, SRAM, difference, require
from platform_test import inputs, VTOR

# Verified against stock at the third constructor, excluding the two
# alignment bytes. Clock keys are wait count, ready bit and PLL delay.
GLOBALS = "58f3a77ca888fbc80bc6e5be3992ce11620dc887ed0f69d2204be92837eb0a06"
CLOCKS = {
	(0, 1, 0): "862d7fea39e847342b740fd555cb7e5ceffe2e6e4007d77debcc77e9a34b258f",
	(1279, 1, 8): "06779e0230afc646323dd8cf335d944be190ad5c8db56af20d4df30cfec0d32e",
	(1280, 0, 0): "a91c289fa55ceefbce8daf4b001343f4af6e5b3c622f253c12395b45790c5a76",
	(2, 0, 0): "474741440ce5217efb38f73347f230a21e8ed34e8a5e68ff7cddff687601a04c",
}
STACK = 0x2000f690
HANDLERS = {
	**SLOTS,
	15: "systick_irq",
	22: "exti0_irq",
	23: "exti1_irq",
	24: "exti2_irq",
	25: "exti3_irq",
	26: "exti4_irq",
	31: "transfer_dma_irq",
	39: "exti9_5_irq",
	44: "tim2_irq",
	45: "tim3_irq",
	46: "tim4_irq",
	53: "usart1_irq",
	55: "usart3_irq",
	56: "exti15_10_irq",
	65: "sdio_irq",
	66: "tim5_irq",
	70: "tim6_irq",
	71: "tim7_irq",
}


def check_vectors(machine, entries, raw, offsets, elf=None):
	if elf is None:
		elf = ELFFile(BytesIO((build.OUT/"compare.elf").read_bytes()))
	names = build.symbols(elf)
	table = names["openq5_vectors"]
	expected = [STACK, elf["e_entry"]]
	require(expected[1] == names["openq5_entry"] and expected[1] & 1)
	require(table % 512 == 0 and len(HANDLERS) == 69)
	for slot in range(2, 76):
		handler = HANDLERS.get(slot)
		expected.append((entries["q5_"+handler] | 1) if handler else 0)
	vectors = unpack_from("<76I", machine.cpu.mem_read(table, 304))
	require(vectors == tuple(expected), "Linked vector mismatch", difference(vectors, expected))
	if raw is not None:
		original = unpack_from("<76I", raw)
		require(original[0] == STACK)
		for slot in range(1, 76):
			name = "reset_handler" if slot == 1 else HANDLERS.get(slot)
			offset = offsets["q5_"+name] if name else None
			require(original[slot] == (FLASH+offset+1 if offset else 0), "Stock vector", slot, name)
	return vectors[:2]


def reset(machine, vectors, ram, clock, entries):
	u = machine.cpu
	machine.write(SRAM, ram)
	inputs(machine, Random(0x72bbc), *clock)
	u.reg_write(arm.UC_ARM_REG_SP, vectors[0])
	# Reset must not depend on a caller passing a data pointer in R0.
	for i, reg in enumerate(REGS):
		u.reg_write(reg, 0x12400000 + 4*i)
	reached = []
	def constructor(cpu, pc, size, data):
		if entries is None:
			slot = cpu.reg_read(REGS[4]) - FLASH
			require(slot == 0x730f0+4*len(reached), "Unexpected constructor slot", hex(slot))
			if slot == 0x730f8:
				cpu.emu_stop()
				return
		reached.append(pc)

	if entries is None:
		# Stop immediately before the third BLX. No external code is mapped.
		stop = FLASH + 0x72fbe
		u.hook_add(uc.UC_HOOK_CODE, constructor, None, stop, stop)
		u.emu_start(vectors[1], 0, count=600000)
		require(reached == [stop, stop] and u.reg_read(REGS[4]) == FLASH+0x730f8)
	else:
		stop = entries["q5_main"]
		targets = [entries["q5_init_timer_objects"], entries["q5_init_motion_objects"]]
		for target in targets:
			u.hook_add(uc.UC_HOOK_CODE, constructor, None, target, target)
		u.emu_start(vectors[1], stop, count=600000)
		require(reached == targets, "Constructor order", reached)
	require(u.reg_read(arm.UC_ARM_REG_PC) == stop, "Reset failed to reach boundary")
	require(not any(machine.inputs.values()), "Missing clock register reads")
	require(machine.events[-1] == ("write", VTOR, 4, 0x08000000))
	state = bytes(u.mem_read(SRAM, DATA))
	require(state[0x28b6:0x28b8] == ram[0x28b6:0x28b8])
	require(state[0xce8c:] == ram[0xce8c:DATA])
	return state, machine.events


def trace_digest(events):
	return sha256(b"".join(pack("<BIBI", kind == "write", addr, size, value)
		for kind, addr, size, value in events)).hexdigest()


def verify(sections, entries, raw=None, offsets=None):
	vectors = check_vectors(Machine(sections, {}), entries, raw, offsets)
	count = 0
	for ram in (bytes(65536), b"\xff"*65536, Random(0x730e0).randbytes(65536)):
		for clock, digest in CLOCKS.items():
			state, events = reset(Machine(sections, {}), vectors, ram, clock, entries)
			if raw is not None:
				stock = Machine({FLASH+0x8000: raw[0x8000:]}, {})
				before, trace = reset(stock, unpack_from("<II", raw), ram, clock, None)
				require(state == before, "Startup RAM", difference(state, before))
				require(events == trace, "Startup transactions", difference(events, trace))
			require(sha256(state[:0x28b6] + state[0x28b8:0xce8c]).hexdigest() == GLOBALS,
				"Unexpected initialized state")
			require(trace_digest(events) == digest, "Unexpected reset transactions", clock)
			count += 1
	return count
