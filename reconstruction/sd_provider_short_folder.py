"""Verify the high slots, folder flags and reverse cursor in the linked scanner."""
from collections import Counter
from contextlib import ExitStack

from card_job_test import Services, running
from machine import REGS, require
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import press
from sd_board_complete import foreground
from sd_board_job import ControlPanel, OK
from sd_board_mount import Volume
from sd_board_resume import DONE, FAN
from sd_board_short_folder import CASES, CHILD, select_child
from sd_browser_start import COUNT, CURSOR
from sd_files import FILE, POSITION
from sd_position import ACTIVE, OFFSET
import storage_replies as service


class Reverse(Services):
	def connect(self, *args):
		super().connect(*args)
		self.previous = []

	def stop(self, u, pc, width, stage):
		if u.reg_read(REGS[0]) == service.PREVIOUS:
			self.previous.append((self.m.read(CURSOR), self.m.read(COUNT)))
		super().stop(u, pc, width, stage)


def exercise(stack, sections, entries, panel, k, keep, skip):
	v = Volume(k, 1, 2048)
	b = Reverse(sections, entries, bytes(2048), False)
	b.connect(stack, panel, v, v.blocks, False)
	b.start(0x5c)
	b.send(b"M114\n")
	m = b.m
	boards = [b]
	snapshot = select_child(boards, keep, skip)
	require(b.previous == [(i, 0) for i in range(4+skip, -1, -1)]+([] if skip else [(0, 1)]))
	press(boards, OK, 3)
	require(b.dialogs == [(service.SELECT, CHILD[0]), (service.START, CHILD[0])])
	require(b.opens[-1] == (CHILD[0], 1) and m.read(FILE) == m.read(LOCKS) == VOLUME)
	running(boards, 1, 1, 1)
	before = b.visits["q5_dispatch_command"]
	foreground(boards, CHILD[1])
	require(m.read(FAN, 1) == 61 and m.read(POSITION) == m.read(FILE+OFFSET) == len(CHILD[1]))
	foreground(boards, "end of child")
	require(not m.read(FILE+ACTIVE, 1) and b.uart[-1] == DONE and b.visits["q5_dispatch_command"] == before+1)
	b.send(b"M22\n")
	require(not m.read(LOCKS) and not m.read(FILE) and b.disk.blocks == snapshot)
	b.check()
	return dict(boots=1, scans=len(b.scans), previous=len(b.previous), rows=keep,
		repeated_zero=int(not skip), commands=1, sdio=len(b.served))


def verify(sections, entries):
	panel = ControlPanel(sections, entries)
	total = Counter()
	for args in CASES:
		with ExitStack() as stack:
			total.update(exercise(stack, sections, entries, panel, *args))
	return dict(total)
