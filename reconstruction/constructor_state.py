"""Bound what the mapped startup can tell us about the third constructor."""
from itertools import product
from struct import pack_into

import unicorn as uc
from unicorn import arm_const as arm

from board_link import Board, CONFIG_FILE, CONSTRUCTOR, PRINT_POLL, PRINT_SETUP, compare
from display_bus import PANEL
from machine import FLASH, REGS, require
from sd_board_job import CURSOR, HISTORY
from sd_files import FILE
from sd_main_loop import WRITING
from sd_reopen import STATUS

SERIAL_QUEUE = 0x2000b95c
MAIN_ENTRY = 0
# No call goes to an unknown target. The two inputs below give different
# post-constructor states and the same observable idle serial behavior.
STAGES = (CONSTRUCTOR, MAIN_ENTRY, CONFIG_FILE, PRINT_SETUP, PRINT_POLL, PRINT_POLL)
READS = ((CONFIG_FILE, PANEL, 2), (PRINT_SETUP, STATUS, 1),
	(PRINT_POLL, WRITING, 1), (PRINT_POLL, STATUS, 1))
READ_OFFSETS = (0x22a3a, 0x2277a, 0x105e6, 0x2277a)


class Startup(Board):
	def __init__(self, *args, seed):
		super().__init__(*args)
		self.seed = seed
		self.snapshots = []
		self.reads = []
		self.sites = []
		self.u.hook_add(uc.UC_HOOK_MEM_READ | uc.UC_HOOK_MEM_WRITE,
			self.access, None, FILE, PANEL+1)

	def access(self, u, kind, address, width, value, unused):
		if not self.stages:
			# The scatter loader has to zero this range before the call.
			return
		require(kind == uc.UC_MEM_READ, hex(address), width, hex(value))
		self.reads.append((self.stages[-1], address, width))
		if self.original:
			self.sites.append(u.reg_read(arm.UC_ARM_REG_PC)-FLASH)

	def snapshot(self, stage):
		# Status is the next byte after the cursor. The LCD identifier
		# is a separate halfword between that byte and the EEPROM mirror.
		state = bytes(self.u.mem_read(FILE, STATUS+1-FILE))
		self.snapshots.append((stage, state, self.m.read(SERIAL_QUEUE)))

	def prepare(self, u, pc, width, unused):
		self.snapshot(MAIN_ENTRY)
		super().prepare(u, pc, width, unused)

	def stop(self, u, pc, width, stage):
		if self.original:
			if stage == CONSTRUCTOR and u.reg_read(REGS[4]) != FLASH+0x730f8:
				return
		else:
			stage = u.reg_read(REGS[0])
		self.snapshot(stage)
		if stage == CONSTRUCTOR and self.seed:
			# Explicit supplied effects. The last visible constructor
			# clears the queue. It does not initialize the history cursor.
			self.m.write(CURSOR, HISTORY)
			self.m.write(SERIAL_QUEUE, 0xdeadbeef)
		super().stop(u, pc, width, stage)

	def check_trace(self):
		require(tuple(self.reads) == READS, self.reads)
		if self.original:
			require(tuple(self.sites) == READ_OFFSETS, self.sites)
		empty = bytes(STATUS+1-FILE)
		state = bytearray(empty)
		if self.seed:
			pack_into("<I", state, CURSOR-FILE, HISTORY)
		require([row[0] for row in self.snapshots] == list(STAGES))
		for stage, snapshot, queue in self.snapshots:
			require(snapshot == (empty if stage == CONSTRUCTOR else state), stage)
			require(queue == 0, stage)


def verify(sections, entries, raw=None, offsets=None):
	starts = 0
	for delta, fill in product((False, True), (0x5a, 0xff)):
		replies = []
		for seed in (False, True):
			boards = [Startup(sections, entries, bytes(2048), delta, seed=seed)]
			if raw is not None:
				stock = {name: FLASH+off for name, off in offsets.items()}
				boards.insert(0, Startup(None, stock, bytes(2048), delta, raw, seed=seed))
			for board in boards:
				board.start(fill)
			compare(boards, "idle boot")
			for board in boards:
				board.send(b"M114\n")
				board.check_trace()
			compare(boards, "idle position")
			b = boards[-1]
			replies.append((b.uart, b.calls, b.interrupts, bytes(b.eeprom)))
			starts += 1
		require(replies[0] == replies[1], delta, fill)
	return dict(resets=starts, commands=starts, accesses=len(READS)*starts)
