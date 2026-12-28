"""Separate the mapped M23 continuation from a choice of card service reply."""
from collections import Counter

from dispatch_m_test import NAME
from machine import REGS, require
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import call, scratch
from sd_board_capture import line
from sd_board_capture_replay import ReplayBoard, command, open_job
from sd_board_complete import foreground
from sd_board_job import CURSOR, HISTORY, LENGTH
from sd_board_mount import compare, models
from sd_board_multi import mount
from sd_board_resume import DONE, FAN, JOB
from sd_command_service import SELECTED
from sd_files import FILE, POSITION
from sd_position import ACTIVE, OFFSET
from sd_reopen import STATUS
from sd_scan import DEBUG
from sd_selection_cases import JOBS, OTHER, media


class ChoiceBoard(ReplayBoard):
	def attach(self, *args):
		super().attach(*args)
		self.restore = False
		self.names = []
		self.seeks = []
		self.at(self.entries["q5_file_seek"], self.seek)

	def seek(self, u, pc, width, unused):
		self.seeks.append((u.reg_read(REGS[0]), u.reg_read(REGS[1])))

	def command(self, *args):
		m = self.m
		before = m.string(SELECTED), m.string(NAME)
		super().command(*args)
		self.names.append(before)
		if self.restore:
			# The external call has returned but its continuation has not run.
			# Supply just the old path bytes at the source of the mapped copy.
			require(self.requests[-1] == (23, OTHER) and before == (JOB, OTHER))
			m.write(NAME, before[0]+b"\0")
			self.restore = False


def start(boards):
	for b in boards:
		b.m.write(DEBUG, 1, 1)
	path = command(boards, 32)
	m = open_job(boards, path, 1)
	require(path == JOB and m.read(FILE+12) == len(JOBS[0]))
	for b in boards:
		b.m.write(SELECTED, path+b"\0")
		b.m.write(LENGTH, len(JOBS[0]))
		b.m.write(CURSOR, HISTORY)
		b.m.write(FILE+OFFSET, 0)
		b.m.write(FILE+ACTIVE, 1, 1)
		b.m.write(STATUS, 1, 1)
	compare(boards, "explicit first job")
	foreground(boards, "before second request")
	require(m.read(POSITION) == m.read(FILE+OFFSET) == 9 and m.read(FAN, 1) == 45)


def second(boards, code, restore):
	for b in boards:
		b.restore = restore
	name = OTHER if code == 23 else OTHER[3:]
	cmd = b"M%d " % code
	s, _ = line(boards, cmd+OTHER[3:]+b"\n", cmd+name, 0x8002, name, command=True)
	require(s.text == name)
	selected = OTHER if code == 23 and not restore else JOB
	for b in boards:
		require(not b.restore and b.names[-1][0] == JOB)
		if code == 23:
			require(b.names[-1][1] == OTHER and b.m.string(NAME) == selected)
		require(b.m.string(SELECTED) == selected)
		require(b.m.read(FILE) == b.m.read(LOCKS) == VOLUME and b.m.read(FILE+16) == 5)
		require(b.m.read(POSITION) == b.m.read(FILE+OFFSET) == 9 and b.m.read(FILE+ACTIVE, 1) == 1)
		require(b.opens[-1] == (JOB, 1) and len(b.played) == 1)
	return selected


def exercise(systems, clusters, code, crc, restore):
	boards = mount(systems, media(clusters), 2, False, cls=ChoiceBoard)
	start(boards)
	selected = second(boards, code, restore)
	first = len(boards[0].opens)
	for b in boards:
		if crc:
			b.failure = len(b.served)
			b.fault = 2
	foreground(boards, "next cluster")
	changed = crc and selected == OTHER
	fan = 67 if changed else 75
	for b in boards:
		m = b.m
		require(m.read(FAN, 1) == fan and b.played[-1][0] == b"M106 S%d" % fan)
		require(m.read(POSITION) == m.read(FILE+OFFSET) == 521)
		require(m.read(FILE+16) == (8 if changed else 5))
		if crc:
			require(b.served[b.failure] == 2 and b.disk.transfers[b.failure] == (False, b.volume.first, 1, True))
			require(b.opens[first:] == [(selected, 1)] and b.seeks == [(FILE, 512)])
		else:
			require(not b.seeks and len(b.opens) == first)
		b.check()
	foreground(boards, "last report")
	foreground(boards, "EOF")
	for b in boards:
		require(len(b.played) == 3 and b.played[-1][0] == b"M114" and b.uart[-1] == DONE)
		require(not b.m.read(STATUS, 1) and not b.m.read(FILE+ACTIVE, 1))
		require(b.disk.blocks == b.volume.blocks)
	with scratch(boards):
		m = call(boards, 0, "file_close", FILE)
		require(not m.read(FILE) and not m.read(LOCKS))
	require(b.visits["q5_finish_command"] == len(b.requests) + len(b.played))
	return dict(resets=1, commands=len(b.requests), requests=2, dispatched=3, faults=int(crc), restored=int(restore),
		reopened_other=int(changed), sdio=len(boards[0].served))


def verify(sections, entries, raw=None, offsets=None):
	total = Counter()
	systems = list(models(sections, entries, raw, offsets))
	for clusters in (1000, 5000, 90000):
		for code, crc, restore in ((32, True, False), (23, False, False), (23, True, False), (23, True, True)):
			total.update(exercise(systems, clusters, code, crc, restore))
	return dict(total)
