"""Interrupt the simulated release of a previous heater pulse at each ARM instruction."""
from io import BytesIO

from elftools.elf.elffile import ELFFile
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_PRIMASK

import build
from machine import require
from simulated_stop_test import RESET_OUTPUTS, STOP, configured
from thermal_board_display_interrupt import run_timers
from thermal_board_test import IRQS, ROOM, SYSTICK, TIM4, ThermalBoard, h, pwm
from thermal_tune_boundary import sets
from tuning_samples_test import TARGET, tune

SET = [("write", port, 4, bit) for port, bit in pwm.PORTS[:2]]


def prepare(b):
	b.send(b"M104 S200\n")
	b.send(b"M140 S60\n")
	ThermalBoard.elapsed(b, ROOM, ROOM)
	require(b.clock.count[TIM4] == 390 and b.m.read(h.DUTY, 2) == 0xffff)
	# Event 513 sets both pins. Stop just before the next phase zero.
	run_timers(b, 378, (ROOM, ROOM))
	while b.clock.first() != TIM4:
		base = b.clock.first()
		if base != SYSTICK:
			b.m.write(base+16, 1, 2)
		b.interrupt(IRQS[base])
		b.clock.advance(b.m, base)
	require(b.clock.count[TIM4] == 768 and sets(b.m) == SET)
	require(b.m.read(h.DUTY, 2) == b.m.read(pwm.LATCH, 2) == 0xffff)
	b.m.events.clear()


def interrupt(b, channel, when):
	# Derive the addresses and executed instructions from this build.
	elf = ELFFile(BytesIO((build.OUT/b.executable).read_bytes()))
	item, = elf.get_section_by_name(".symtab").get_symbol_by_name("openq5_drop_heater_outputs")
	first = item["st_value"] & ~1
	trace = []

	def boundary(cpu, pc, width, user):
		require(not cpu.reg_read(UC_ARM_REG_PRIMASK))
		trace.append(pc-first)
		if pc-first == when:
			run_timers(b, 1, (ROOM, ROOM))

	hook = b.u.hook_add(UC_HOOK_CODE, boundary, None, first, first+item["st_size"]-1)
	b.u.ctl_flush_tb()
	try:
		reply = tune(b, channel, 151 if channel else 276)
	finally:
		b.u.hook_del(hook)
		b.u.ctl_flush_tb()
	require(reply.endswith(TARGET) and b.clock.count[TIM4] == 768+(when is not None))
	require(not b.m.read(STOP, 1) and not b.m.read(h.DUTY, 2) and b.m.read(h.TUNE, 1) == 255)
	require(not b.m.read(h.FIRST+12) and not b.m.read(h.BED+12))
	# A zero in SRAM is insufficient. Determine the last write to each
	# simulated pin independently, starting with both high.
	high = []
	for on, off in zip(SET, RESET_OUTPUTS, strict=True):
		writes = [event for event in b.m.events if event in (on, off)]
		require(off in writes)
		high.append(writes[-1] == on)
	return trace, any(high), b.m.read(pwm.LATCH, 2)


def verify(sections, entries):
	total = 0
	for channel in (0, 1):
		with configured(sections, entries) as b:
			prepare(b)
			sites, high, latch = interrupt(b, channel, None)
			require(not high and not latch and sites and len(sites) == len(set(sites)))
		for offset in sites:
			with configured(sections, entries) as b:
				prepare(b)
				trace, high, latch = interrupt(b, channel, offset)
				require(trace == sites and not high and not latch, channel, offset, high, latch)
				b.m.events.clear()
				run_timers(b, 256, (ROOM, ROOM))
				require(b.clock.count[TIM4] == 1025 and not sets(b.m))
				require(not b.m.read(pwm.LATCH, 2) and not b.m.read(h.DUTY, 2))
				total += 1
	return dict(controls=2, interruptions=total, high_after_release=0, stale_latches=0)
