"""Inject a single read CRC error while the C scanner is inside directory_read."""
from collections import Counter
from contextlib import ExitStack

from card_job_test import Services
from machine import REGS, require
from sd_board_browser import media
from sd_board_job import ControlPanel
from sd_board_scan_fault import CASES, navigate
from sd_browser_start import CURSOR


class ReadFault(Services):
	def connect(self, *args):
		super().connect(*args)
		self.target = None
		self.watch = False
		self.info = None
		self.sector = None
		self.at(self.entries["q5_directory_read"], self.before)

	def stop(self, u, pc, width, stage):
		if self.target == (u.reg_read(REGS[0]), self.m.read(CURSOR)):
			self.watch = True
		super().stop(u, pc, width, stage)

	def before(self, u, pc, width, user):
		if not self.watch:
			return
		directory = u.reg_read(REGS[0])
		advance = self.target[1] == 5
		if self.m.read(directory+6, 2) != (15 if advance else 0):
			return
		# Either the directory data, or the FAT link after the last slot.
		self.sector = self.volume.first if advance else self.m.read(directory+16)
		if advance:
			self.info = u.reg_read(REGS[1])
		self.fault, self.failure = 2, len(self.served)
		self.watch = False
		self.target = None

	def transfer(self):
		if self.info is not None:
			# file_info has populated BOX. Advancing to the next sector
			# still has to read the FAT before the result can be used.
			require(self.m.string(self.info+9) == b"BOX" and self.m.read(self.info+8, 1) == 16)
			self.info = None
		return super().transfer()


def exercise(stack, sections, entries, panel, k, site, index):
	v = media(sections, entries, k)
	b = ReadFault(sections, entries, bytes(2048), False)
	b.connect(stack, panel, v, v.blocks, False)
	b.start(0x5c)
	b.send(b"M114\n")
	result = navigate([b], site, index, True)
	require(b.target is None and not b.watch and b.info is None and b.sector is not None)
	require(b.disk.transfers[b.failure] == (False, b.sector, 1, True))
	return result


def verify(sections, entries):
	panel = ControlPanel(sections, entries)
	total = Counter()
	for args in CASES:
		with ExitStack() as stack:
			total.update(exercise(stack, sections, entries, panel, *args))
	return dict(total)
