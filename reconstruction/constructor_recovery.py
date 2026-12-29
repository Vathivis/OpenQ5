"""Identify the first write and read of the history cursor on a recovery boot."""
import unicorn as uc
from unicorn import arm_const as arm

from board_link import CONFIG_FILE, CONSTRUCTOR, PRINT_POLL, PRINT_SETUP
from machine import FLASH, REGS, require
from sd_board_job import CURSOR, HISTORY
from sd_board_mount import COMMANDS, compare, models, save, session
from sd_board_resume import JOB, MOVE, TAIL, ResumeBoard, check_scan, prepare, run_job


class History(ResumeBoard):
	def attach_job(self, *args):
		super().attach_job(*args)
		self.accesses = []
		self.sites = []
		self.cursors = []
		self.u.hook_add(uc.UC_HOOK_MEM_READ | uc.UC_HOOK_MEM_WRITE,
			self.access, None, HISTORY, CURSOR+3)
		self.at(self.entries["q5_resume_reopen"], self.reopen)

	def access(self, cpu, kind, address, width, value, unused):
		if not self.stages:
			return
		require(width == 4)
		write = kind == uc.UC_MEM_WRITE
		self.accesses.append((write, address, value if write else self.m.read(address)))
		if self.original:
			self.sites.append(cpu.reg_read(arm.UC_ARM_REG_PC)-FLASH)

	def reopen(self, cpu, pc, width, unused):
		self.cursors.append(("reopen", self.m.read(CURSOR)))

	def stop(self, cpu, pc, width, stage):
		if self.original:
			if stage == CONSTRUCTOR and cpu.reg_read(REGS[4]) != FLASH+0x730f8:
				return
		else:
			stage = cpu.reg_read(REGS[0])
		self.cursors.append((stage, self.m.read(CURSOR)))
		if stage == CONSTRUCTOR:
			# Model two possible constructor results without calling
			# the missing entry or supplying a cursor at the first move.
			self.m.write(CURSOR, self.initial_cursor)
		super().stop(cpu, pc, width, stage)

	def check_history(self, offset):
		first = self.initial_cursor
		require(self.cursors == [(CONSTRUCTOR, 0), (CONFIG_FILE, first), (PRINT_SETUP, first),
			("reopen", first), (PRINT_POLL, HISTORY)]+[(PRINT_POLL, HISTORY+4)]*(len(TAIL)+1))
		require(self.accesses == [(True, CURSOR, HISTORY), (False, CURSOR, HISTORY),
			(True, HISTORY, offset+len(MOVE)), (True, CURSOR, HISTORY+4)])
		if self.original:
			require(self.sites == [0x9798, 0x967e, 0x9686, 0x9696])


def verify(sections, entries, raw=None, offsets=None):
	systems = list(models(sections, entries, raw, offsets))
	for clusters in (1000, 5000, 90000):
		volume, data, offset = prepare(clusters, 2, 2048)
		before = session(systems, volume, 2, True)
		sector = save(before)
		outcomes = []
		for cursor in (0, HISTORY+16):
			boards = []
			for (code, starts, image), old in zip(systems, before, strict=True):
				# Same retained path and supplied mount as sd_board_resume.
				chip = bytearray(old.eeprom)
				chip[0x474:0x494] = JOB.ljust(32, b"\0")
				b = History(code, starts, chip, True, image)
				b.initial_cursor = cursor
				b.attach_job(volume, 2, old.disk.blocks)
				b.start(0xcd)
				check_scan(b, data, offset, sector)
				boards.append(b)
			compare(boards, "selected after restart")
			run_job(boards, data, offset)
			for b in boards:
				b.check_history(offset)
			b = boards[-1]
			outcomes.append((b.uart, b.calls, b.interrupts, bytes(b.eeprom), b.disk.blocks))
		require(outcomes[0] == outcomes[1])
	return dict(resets=9, serial=3*len(COMMANDS), histories=6, dispatched=6*len(TAIL))
