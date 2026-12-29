"""Record a new file, run it twice and delete it through the linked ARM program."""
from collections import Counter
from contextlib import ExitStack

from card_job_test import ControlPanel, Services, running
from machine import REGS, require
from sd_blocks import LOCKS, VOLUME, VOLUMES
from sd_board_complete import foreground
from sd_board_resume import DONE, FAN
from sd_board_swap import card
from sd_files import FILE, POSITION
from sd_main_loop import WRITING
from sd_position import ACTIVE, MOUNTED, OFFSET
from sd_reopen import STATUS
from sd_provider_missing import ERROR
from sd_record_service import MAIN_RECORD, record


class Workflow(Services):
	def stop(self, u, pc, width, stage):
		if u.reg_read(REGS[0]) == MAIN_RECORD:
			# Observe the pending slot and let the C writer run.
			self.records.append(record(self.m, MAIN_RECORD, False, pc))
			return
		super().stop(u, pc, width, stage)

	def command_line(self, line, reply=b""):
		self.send(line+b"\n")
		require(self.uart[-1] == line+b"\nok 0\r\n"+reply, line, self.uart[-1])


def closed(m):
	require(not m.read(FILE) and not m.read(LOCKS) and not m.read(LOCKS+12))
	require(not m.read(WRITING, 1))


def exercise(stack, sections, entries, panel, clusters):
	v = card(None, clusters=clusters)
	b = Workflow(sections, entries, bytes(2048), False)
	b.records = []
	b.connect(stack, panel, v, v.blocks, False)
	b.start(0x5c)
	b.send(b"M114\n")
	b.check()
	m = b.m
	send = b.command_line
	send(b"M21")
	send(b"M28 RUN.GCO")
	require(m.read(WRITING, 1) == 1 and m.read(FILE) == m.read(LOCKS) == VOLUME)
	for value in (11, 22, 33):
		send(b"M106 S%d" % value)
		require(not m.read(FAN, 1))
	send(b"M29")
	require(b.records == [0, 0, 0, 1])
	closed(m)
	send(b"M22")
	require(not m.read(VOLUMES+4) and not m.read(FILE+MOUNTED, 1))
	send(b"M21")
	send(b"M20", b"Begin file list\r\nQ5.CFG\r\nRUN.GCO\r\nEnd file list\r\n")
	send(b"M23 RUN.GCO", b" Size:27\r\nFile selected\r\n")
	send(b"M24")
	running([b], 1, 1, 1)
	for index, value in enumerate((11, 22, 33), 1):
		foreground([b], value)
		require(m.read(FAN, 1) == value and m.read(POSITION) == m.read(FILE+OFFSET) == 9*index)
		if index == 1:
			send(b"M25")
			send(b"M27", b"SD printing byte 9/27\r\n")
			foreground([b], "paused")
			running([b], 0, 2, 0)
			require(m.read(POSITION) == m.read(FILE+OFFSET) == 9 and m.read(FAN, 1) == 11)
			send(b"M24")
	foreground([b], "EOF")
	require(b.uart[-1] == DONE)
	# The mapped EOF path leaves a selected, idle reader. M32 must
	# close it before reopening from byte zero. The guarded simulation
	# has a different EOF policy and its own tests.
	require(not m.read(FILE+ACTIVE, 1) and not m.read(STATUS, 1))
	require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.read(LOCKS+10, 2) == 1)
	send(b"M27", b"Not SD printing\r\n")
	send(b"M32 RUN.GCO")
	running([b], 1, 1, 1)
	require(m.read(POSITION) == m.read(FILE+OFFSET) == 0 and m.read(LOCKS+10, 2) == 1)
	foreground([b], "restart")
	require(m.read(FAN, 1) == 11 and m.read(POSITION) == m.read(FILE+OFFSET) == 9)
	send(b"M22")
	closed(m)
	send(b"M21")
	send(b"M30 RUN.GCO")
	send(b"M22")
	send(b"M21")
	send(b"M20", b"Begin file list\r\nQ5.CFG\r\nEnd file list\r\n")
	send(b"M32 RUN.GCO", ERROR)
	closed(m)
	running([b], 0, 0, 0)
	require({code for code, _ in b.commands} == {20, 21, 22, 23, 24, 25, 27, 28, 30, 32})
	require(not b.masked)
	b.check()
	return dict(boots=1, recorded=3, file_commands=4, deleted=1, sdio=len(b.disk.transfers))


def verify(sections, entries):
	total = Counter()
	panel = ControlPanel(sections, entries)
	for clusters in (1000, 5000, 90000):
		with ExitStack() as stack:
			total.update(exercise(stack, sections, entries, panel, clusters))
	return dict(total)
