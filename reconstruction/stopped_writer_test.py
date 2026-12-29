"""Interrupt an accepted M28 writer, including a failed M29 directory write."""
from collections import Counter
from contextlib import ExitStack

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_PRIMASK

from cold_start import Panel, outputs_off, profile_volume
from machine import REGS, require
from sd_blocks import LOCKS, VOLUME
from sd_board_close_fault import DIRTY
from sd_files import FILE, FLAGS, POSITION
from sd_main_loop import WRITING
from sd_provider_record_errors import ERROR
from simulated_panel_test import CARDS, COLD_REPORT, IDLE, JOB, KEYS, PROFILE_DATA, PrintPanel
from simulated_stop_test import STOP, STOPPED, immediate
from thermal_board_incoming import enqueue, queued


def suspend(b, name):
	pc = b.entries[name]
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
	require(b.u.reg_read(REGS[0]) == FILE and not queued(b.m))
	return pc | 1


def run(b, closing):
	m = b.m
	b.send_line(b"M104 S200", b"TargetExtr0:200\r\n")
	b.send_line(b"M140 S65", b"TargetBed:65\r\n")
	b.send_line(b"M28 RUN.GCO")
	b.send_line(b"M105")
	if closing:
		b.send_line(b"M105")
	require(m.read(WRITING, 1) == 1 and m.read(FILE) == m.read(LOCKS) == VOLUME)
	require(m.read(LOCKS+10, 2) == 0x100)
	attempts = []

	def finish(cpu, pc, width, user):
		if m.read(STOP, 1):
			require(cpu.reg_read(REGS[0]) == FILE and m.read(STOP, 2) == 0x101)
			outputs_off(b)
			attempts.append(m.read(POSITION))

	b.at(b.names["openq5_end_record"] & ~1, finish)
	line = b"M29\n" if closing else b"M105\n"
	b.queue_serial(line)
	pc = suspend(b, "q5_file_sync" if closing else "q5_file_write")
	require(m.read(POSITION) == (10 if closing else 5))
	enqueue(b, b"M112\n")
	immediate(m)
	require(queued(m) == 5 and not attempts and m.read(WRITING, 1) == 1)
	# File data, primary FAT, second FAT, directory read, then directory write.
	b.failure = len(b.served)+4
	b.fault = 2
	b.run_to_poll(pc)
	require(b.disk.transfers[b.failure] == (True, b.volume.root, 1, True))
	require(attempts == [10] and m.read(STOP, 2) == 0x101)
	error = ERROR if closing else b"Error:Stop could not close file\r\n"
	require(b.uart[-1] == line+b"ok 0\r\nM112\n"+error+STOPPED)
	require(b.records == ([0, 0, 1] if closing else [0, 0]))
	require(m.read(FLAGS, 1) == 0x8a)
	if closing:
		# The failed M29 left the new root dirty. Stop gets one sync
		# attempt after the immediate output shutdown.
		require(b.disk.transfers[b.failure+1] == (True, b.volume.root, 1, False))
		require(not m.read(FILE) and not m.read(LOCKS) and not m.read(WRITING, 1) and not m.read(DIRTY, 1))
	else:
		require(len(b.served) == b.failure+1 and m.read(DIRTY, 1))
		require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.read(LOCKS+10, 2) == 0x100)
		require(m.read(WRITING, 1) == 1)
	root = b.disk.blocks[b.volume.root]
	entry, = [root[i:i+32] for i in range(0, 512, 32) if root[i:i+11] == b"RUN     GCO"]
	require(int.from_bytes(entry[28:32], "little") == (10 if closing else 0))
	require(queued(m) == 5 and b.cycle() == b"ok 0\r\n" and not queued(m))
	before = len(b.served), b.visits["q5_file_close"], list(b.records)
	for cmd in (b"M104 S200", b"M29", b"M999", b"M32 RUN.GCO"):
		b.send_line(cmd, STOPPED)
		outputs_off(b)
	b.send_line(b"M105", COLD_REPORT)
	require(before == (len(b.served), b.visits["q5_file_close"], b.records))
	require(attempts == [10] and m.read(WRITING, 1) == int(not closing))
	require(m.read(FILE) == m.read(LOCKS) == (0 if closing else VOLUME))


def verify(sections, entries):
	# A failed writer must still own its lock at the end of the test.
	# The normal successful-job context requires that every lock is free.
	for closing, (clusters, fill) in zip((False, True), CARDS[1:], strict=True):
		v, _ = profile_volume(sections, entries, clusters, PROFILE_DATA, job=(JOB, b"M105\n"))
		b = PrintPanel(sections, entries, bytes(2048))
		b.records = []
		with ExitStack() as stack:
			b.connect(stack, Panel(KEYS), v, dict(v.blocks), False)
			stack.enter_context(b.watch_memory(fill))
			b.start(fill)
			require(b.checked and b.stages == [1, 2, 3, 4])
			b.display()
			b.message(IDLE)
			outputs_off(b)
			run(b, closing)
			b.check()
			require(b.routed == b.interrupts+Counter(sdio_irq=len(b.served)))
			reads = sum(not write and not error for write, _, _, error in b.disk.transfers)
			require(b.host_writes["sdio"] == reads and not b.calls)
			outputs_off(b)
	return dict(boots=2, failed_stop_close=1, retried_m29=1, stopped_end_attempts=2)
