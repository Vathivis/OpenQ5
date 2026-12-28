"""Drain a UART burst while a real motion queue finishes between receive passes."""
from collections import Counter

from unicorn import arm_const as arm

from board_link import TIM2, TIM4
from machine import EXIT, FLASH, REGS, require
from reports import output
from sd_board_capture import FINISH, CaptureBoard, boot, compare, feed, numbered, snapshot
from sd_board_resume import FAN
from sd_command_service import resume
from sd_drain import END_SITE, RECORD_SITE
from sd_main_loop import MOVES, WRITING
from sd_record_service import DRAIN_RECORD, MAIN_RECORD, record
from sd_scan import PENDING

STACK = 0x2000f000
SETUP = (b"G92 X40 Y40 Z5\n", b"G1 X41 Y42 Z6 F1500\n", b"M28 TEST.GCO\n")
FIRST = numbered(b"N1 G1 F700")
BURST = FIRST+b"\nM106 S33;note:\nM117 Status message*0\nM29 STOP\nM106 S74\nM114\n"


class DrainBoard(CaptureBoard):
	def __init__(self, *args):
		super().__init__(*args)
		self.in_drain = False
		self.at(self.entries["q5_receive_commands"], self.receive)
		if self.original:
			for site in (RECORD_SITE, END_SITE):
				self.at(FLASH+site, self.drain_record)

	def stop(self, u, pc, width, stage):
		if not self.original and u.reg_read(REGS[0]) == DRAIN_RECORD:
			return self.drain_record(u, pc, width, stage)
		return super().stop(u, pc, width, stage)

	def drain_record(self, u, pc, width, unused):
		require(self.in_drain)
		self.samples.append(snapshot(self.m, DRAIN_RECORD))
		end = record(self.m, DRAIN_RECORD, self.original, pc)
		self.records.append(end)
		if end:
			self.m.write(WRITING, 0, 1)
		resume(self.m, pc, self.original)

	def receive(self, u, pc, width, unused):
		if not self.in_drain:
			return
		if self.restarted:
			self.restarted = False
			return
		self.passes.append(self.m.read(MOVES))
		if len(self.passes) == self.release:
			u.emu_stop()

	def drain(self, release):
		# No mapped caller was identified. Run the entry on a separate
		# frame at the foreground stop, preserving every foreground register.
		u = self.u
		require(self.paused and u.reg_read(arm.UC_ARM_REG_SP) > STACK)
		saved = u.context_save()
		preserved = [u.reg_read(r) for r in REGS[4:12]]
		u.reg_write(arm.UC_ARM_REG_SP, STACK)
		u.reg_write(arm.UC_ARM_REG_LR, EXIT | 1)
		self.in_drain, self.restarted = True, False
		self.passes, self.release = [], release
		u.emu_start(self.entries["q5_drain_commands"] | 1, EXIT, count=2000000)
		if release:
			pc = u.reg_read(arm.UC_ARM_REG_PC)
			require(pc == self.entries["q5_receive_commands"] and self.m.read(MOVES))
			# Allow the movement to finish. The real TIM2, TIM4 and SysTick
			# handlers own the queue and the motor positions throughout.
			self.advance()
			require(not self.m.read(MOVES) and self.clock.count[TIM2] and self.clock.count[TIM4])
			self.restarted = True
			u.emu_start(pc | 1, EXIT, count=2000000)
		require(u.reg_read(arm.UC_ARM_REG_PC) == EXIT and u.reg_read(arm.UC_ARM_REG_SP) == STACK)
		require(not u.reg_read(arm.UC_ARM_REG_PRIMASK) and preserved == [u.reg_read(r) for r in REGS[4:12]])
		self.in_drain = False
		u.context_restore(saved)
		self.uart.append(output(self.m))


def prepare(boards):
	# Deliberately defer the timer schedule until after M28.
	for data in SETUP:
		for b in boards:
			b.queue_serial(data)
			b.respond()
			b.run_to_poll(b.resume)
			require(not b.m.read(PENDING, 1))
		compare(boards, data)
	for b in boards:
		require(b.m.read(MOVES) == 5 and b.m.read(WRITING, 1) == 1 and not b.records)
		require(b.requests == [(28, b"TEST.GCO")])


def drain(boards, data, release, passes, left=0):
	first = len(boards[0].samples)
	for b in boards:
		queue = b.queue_serial(data)
		b.drain(release)
		require(b.passes == [5]*release+[0]*(passes-release), b.passes, release, passes)
		require(not b.m.read(PENDING, 1) and not b.m.read(MOVES))
		require((b.m.read(queue+96)-b.m.read(queue+100)) % 96 == left)
	compare(boards, (data, release))
	return boards[0].samples[first:]


def normal(boards, release):
	prepare(boards)
	samples = drain(boards, BURST, release, 7)
	require([s.where for s in samples] == [DRAIN_RECORD, FINISH]*4+[FINISH]*2)
	require([s.line for s in samples if s.where == FINISH] ==
		[FIRST, b"M106 S33", b"M117 Status message", b"M29 STOP", b"M106 S74", b"M114"])
	for start, finish in zip(samples[:8:2], samples[1:8:2], strict=True):
		require(start.writing and finish.writing == (start.text != b"STOP"))
		require(start.slot == finish.slot and start.buffer == finish.buffer)
		require(start.uart.endswith(b"ok 1\r\n") and finish.uart.startswith(start.uart+b"Echo:"))
	require([s.text for s in samples[:8:2]] == [None, None, b"Status message", b"STOP"])
	for b in boards:
		require(b.records == [0, 0, 0, 1] and not b.m.read(WRITING, 1))
		require(b.m.read(FAN, 1) == 74 and b.uart[-1].count(b"Echo:") == 10)
		require(b"Fanspeed:74\r\n" in b.uart[-1] and b"Fanspeed:33\r\n" not in b.uart[-1])
		require(b"X:41.00 Y:42.00 Z:6.000" in b.uart[-1])
	# The original main-loop frame must still be usable.
	samples, uart = feed(boards, b"M114\n")
	require(len(samples) == 1 and samples[0].where == FINISH and b"X:41.00 Y:42.00 Z:6.000" in uart)


def no_motion(boards):
	# With no queued move the entry makes no receive pass.
	data = b"M28 IDLE.GCO\n"
	require(not drain(boards, data, 0, 0, len(data)))
	samples, _ = feed(boards, b"")
	require(len(samples) == 2 and samples[0].text == b"IDLE.GCO")
	samples, _ = feed(boards, b"M29\n")
	require([s.where for s in samples] == [MAIN_RECORD, FINISH])


def interrupted(boards):
	prepare(boards)
	# M110 updates the requested line number without publishing a command.
	# The drain exits and the foreground receives the rest of the same burst.
	tail = b"M29\n"
	samples = drain(boards, b"M106 S32\nN80 M110\n"+tail, 1, 2, len(tail))
	require([s.where for s in samples] == [DRAIN_RECORD, FINISH] and samples[0].line == b"M106 S32")
	require(boards[0].m.read(WRITING, 1) and not boards[0].m.read(FAN, 1))
	samples, _ = feed(boards, b"")
	require([s.where for s in samples] == [MAIN_RECORD, FINISH] and samples[0].number == 80)
	require(boards[0].records == [0, 1] and not boards[0].m.read(WRITING, 1))


def verify(sections, entries, raw=None, offsets=None):
	total = Counter()
	for release in (0, 1, 3, 5, None):
		boards = boot(sections, entries, raw, offsets, DrainBoard)
		if release is None:
			interrupted(boards)
		elif release:
			normal(boards, release)
		else:
			no_motion(boards)
		b = boards[-1]
		require(b.visits["q5_drain_commands"] == 1)
		total.update(resets=1, commands=b.visits["q5_finish_command"], passes=len(b.passes), serial_bytes=b.interrupts["usart3_irq"],
			drain=sum(s.where == DRAIN_RECORD for s in b.samples), main=sum(s.where == MAIN_RECORD for s in b.samples),
			timer2=b.clock.count[TIM2], timer4=b.clock.count[TIM4])
	return dict(total)
