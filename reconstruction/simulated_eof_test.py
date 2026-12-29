"""Interrupt the last heater target store and the subsequent EOF stop read."""
from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_PRIMASK

from cold_job_test import progress
from cold_start import outputs_off
from machine import require
from sd_position import RECORD
from simulated_board_test import DONE, HALT, IDLE, power
from simulated_stop_test import STOP, STOPPED, off
from thermal_board_display_interrupt import run_timers
from thermal_board_incoming import enqueue, queued
from thermal_board_test import IRQS, ROOM, SYSTICK, TIM4, bits, h, link, pwm
from thermal_tune_boundary import sets

JOB = b"M104 S200\nM140 S60\n"


def prepare(b, samples):
	# Reach EOF before the first full sample. No PWM or motor pulse is needed.
	m = b.m
	b.send_line(b"M32 PRINT.GCO")
	require(b.cycle() == b"TargetExtr0:200\r\n" and not sets(m))
	require(b.cycle() == b"TargetBed:60\r\n" and not sets(m))
	require(m.read(h.FIRST+12) == bits(200) and m.read(h.BED+12) == bits(60))
	run_timers(b, 63, samples)
	while b.clock.first() != TIM4:
		base = b.clock.first()
		if base != SYSTICK:
			m.write(base+16, 1, 2)
		b.interrupt(IRQS[base])
		b.clock.advance(m, base)
	require(m.read(pwm.COUNT) == 63 and not m.read(STOP, 1))
	require(not m.read(h.DUTY, 2) and not m.read(pwm.LATCH, 2))
	require(not m.read(RECORD, 1) and not b.eeprom[0x44c])
	require(not sets(m) and not any(link.pulses(m.events)))


def boundaries(b):
	# Identify both boundaries in this particular compiled ELF.
	stores, pages, reads = [], [], []

	def target(cpu, access, addr, size, value, user):
		require(size == 4 and not value)
		stores.append(cpu.reg_read(UC_ARM_REG_PC))

	def page(cpu, pc, width, user):
		pages.append(cpu.reg_read(UC_ARM_REG_LR) & ~1)

	def stop_read(cpu, access, addr, size, value, user):
		require(addr == STOP and size == 1)
		reads.append(cpu.reg_read(UC_ARM_REG_PC))

	prepare(b, (680, ROOM))
	address = h.BED+12
	b.u.hook_add(UC_HOOK_MEM_WRITE, target, None, address, address)
	b.u.hook_add(UC_HOOK_MEM_READ, stop_read, None, STOP, STOP)
	b.at(b.entries["q5_home_message"], page)
	b.u.ctl_flush_tb()
	require(b.cycle() == DONE and stores and len(pages) == 1)
	require(b.closes == [len(JOB)] and b.eeprom[0x44c] == 0xa9)
	thumb = Cs(CS_ARCH_ARM, CS_MODE_MCLASS | CS_MODE_THUMB)
	write = next(thumb.disasm_lite(bytes(b.u.mem_read(stores[0], 4)), stores[0]))
	read = next(thumb.disasm_lite(bytes(b.u.mem_read(pages[0], 4)), pages[0]))
	# Check the actual stop byte. Register allocation changes when the
	# receiver and the inlined completion path share a different frame.
	require(write[2].startswith("str") and read[2].startswith("ldrb") and reads.count(read[0]) == 1,
		write, read, reads)
	return (write[0], write[0]+write[1]), (read[0], read[0]+read[1])


def interrupt(b, pc, source, after):
	m = b.m
	serial = source == "serial"
	samples = {"tool": (0, ROOM), "bed": (680, 0), "serial": (680, ROOM)}[source]
	prepare(b, samples)
	m.events.clear()
	b.respond()
	b.paused = False
	hook = b.u.hook_add(UC_HOOK_CODE, lambda cpu, *_: cpu.emu_stop(), None, pc, pc)
	b.u.ctl_flush_tb()
	try:
		b.u.emu_start(b.resume, 0, **b.limits)
	finally:
		b.u.hook_del(hook)
		b.u.ctl_flush_tb()
	require(not b.paused and b.u.reg_read(UC_ARM_REG_PC) == pc and not b.u.reg_read(UC_ARM_REG_PRIMASK))
	require(not m.read(h.FIRST+12) and m.read(h.BED+12) == (0 if serial or after else bits(60)))
	require(b.closes == ([len(JOB)] if serial else []))
	if serial:
		enqueue(b, b"M112\n")
	else:
		run_timers(b, 1, samples)
		require((m.read(pwm.FILTERED, 2), m.read(pwm.FILTERED+2, 2)) == samples)
	stopped = serial or not after
	require(m.read(STOP, 1) == int(stopped))
	b.run_to_poll(pc | 1)
	prefix = b"M112\n" if serial else b""
	fault = b"" if serial else b"Error:Heater sensor out of range\r\n"
	want = prefix+(DONE if after else b"")+(fault+STOPPED if stopped else b"")
	require(b.uart[-1] == want, source, after, b.uart[-1])
	require(m.read(RECORD, 1) == b.eeprom[0x44c] == (0xa9 if after else 0))
	require(b.closes == [len(JOB)] and b.visits["q5_fat_unlink"] == int(after))
	require(not sets(m) and not any(link.pulses(m.events)))
	progress(b, len(JOB), 0, opened=False)
	b.message(HALT if stopped else IDLE)
	if serial:
		require(queued(m) == 5 and b.cycle() == b"ok 0\r\n" and not queued(m))
	if stopped:
		b.send_line(b"M32 PRINT.GCO", STOPPED)
		off(m)
	outputs_off(b)


def verify(sections, entries):
	with power(sections, entries, JOB) as b:
		store, read = boundaries(b)
	for source in ("tool", "bed", "serial"):
		for after in (False, True):
			with power(sections, entries, JOB) as b:
				interrupt(b, (read if source == "serial" else store)[after], source, after)
	return dict(boots=7, sensor=4, serial=2, suppressed=3, after_stop_read=1)
