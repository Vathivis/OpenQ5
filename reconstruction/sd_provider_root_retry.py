"""Run the linked scanner with an empty filter result and a root read error."""
from collections import Counter
from contextlib import ExitStack

from card_job_test import Services, running
from machine import require
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import press
from sd_board_complete import foreground
from sd_board_empty import EmptyBoard
from sd_board_job import ControlPanel, OK
from sd_board_mount import Volume
from sd_board_resume import DONE, FAN
from sd_board_root import notice_font
from sd_board_root_retry import CASES, ITEM, first
from sd_browser_page import ROWS, STATE
from sd_files import FILE, POSITION
from sd_position import ACTIVE, OFFSET
import storage_replies as service


class EmptyService(Services, EmptyBoard):
	def wait_clock(self, u, pc, width, user):
		# Schedule ticks only after the C service has returned END.
		if (self.scans and not self.inputs and not self.samples and not self.schedule_ticks
				and self.m.read(STATE, 1) == 2 and not self.m.read(ROWS, 1)):
			self.schedule_ticks = [0, 2999, 1]+([1] if self.wrap else [])
		super().wait_clock(u, pc, width, user)


def exercise(stack, sections, entries, panel, k, error):
	v = Volume(k, 1, 2048)
	b = EmptyService(sections, entries, bytes(2048), False)
	b.connect(stack, panel, v, v.blocks, False)
	b.start(0x5c)
	b.send(b"M114\n")
	m = b.m
	boards = [b]
	snapshot = first(boards, error, True)
	press(boards, OK, 3)
	require(b.dialogs == [(service.SELECT, ITEM[0]), (service.START, ITEM[0])])
	require(b.opens[-1] == (ITEM[0], 1) and m.read(FILE) == m.read(LOCKS) == VOLUME)
	running(boards, 1, 1, 1)
	before = b.visits["q5_dispatch_command"]
	foreground(boards, ITEM[1])
	require(m.read(FAN, 1) == 47 and m.read(POSITION) == m.read(FILE+OFFSET) == len(ITEM[1]))
	foreground(boards, "end after root retry")
	require(not m.read(FILE+ACTIVE, 1) and b.uart[-1] == DONE and b.visits["q5_dispatch_command"] == before+1)
	b.send(b"M22\n")
	require(not m.read(LOCKS) and not m.read(FILE) and b.disk.blocks == snapshot)
	b.check()
	return dict(boots=1, faults=int(error), scans=len(b.scans), waits=3000+int(error),
		commands=1, sdio=len(b.served))


def verify(sections, entries):
	panel = ControlPanel(sections, entries)
	notice_font(panel)
	total = Counter()
	for args in CASES:
		with ExitStack() as stack:
			total.update(exercise(stack, sections, entries, panel, *args))
	return dict(total)
