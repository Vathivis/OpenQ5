"""Compare the visible Q5 browser routines with linked C from reset, with real FAT scans."""
from collections import Counter
from contextlib import ExitStack
from types import SimpleNamespace

from unicorn import arm_const as arm

from mapped_jobs import JOBS, MappedJobs
from card_job_test import ControlPanel
from machine import FLASH, REGS, require
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import ROOT, STAGES, media, press, selected
from sd_board_complete import foreground
from sd_board_contract import FIRST, FOLDER, SECOND, THIRD, page, populate, records
from sd_board_mount import Volume, compare, send
from sd_board_resume import DONE
from sd_board_scan_fault import CASES, navigate
from sd_board_select import OK, choose
from sd_files import FILE, POSITION
from sd_position import ACTIVE, OFFSET
from sd_provider_scan_fault import ReadFault
import storage_replies as service


CALLERS = ("q5_browser_page", "q5_browser_event")
LINKED = ("q5_tick_count", "q5_display_file_name", "q5_dialog_screen")


def frame(u):
	return tuple(u.reg_read(r) for r in (*REGS[4:12], arm.UC_ARM_REG_SP))


class Browser(ReadFault):
	def watch(self, app, original, panel):
		self.frame = None
		self.returns = Counter()
		self.entered = Counter()
		self.original_caller = original
		if not original:
			return panel
		app.mapped.attach(self.m, self.entries, STAGES, callers=CALLERS, linked=LINKED)
		for name in CALLERS:
			self.at(app.mapped.stock[name], self.enter, name)
		for site in STAGES:
			self.at(FLASH+JOBS[site][0]+4, self.returned, site)
		# Use the common fake LCD, touch and SPI device. Its resource
		# installer can overlay the pages in an existing Q5 mapping.
		return SimpleNamespace(attach=lambda m, original: panel.attach(m, original=True))

	def enter(self, u, pc, width, name):
		self.entered[name] += 1

	def stop(self, u, pc, width, stage):
		site = u.reg_read(REGS[0])
		if self.original_caller and site in STAGES:
			require(self.frame is None and u.reg_read(REGS[1]) == FILE)
			require(u.reg_read(arm.UC_ARM_REG_LR) == FLASH+JOBS[site][0]+5)
			self.frame = site, frame(u)
		# The linked observer checks the expected request and arms a
		# transfer fault when requested. It writes no directory answers.
		super().stop(u, pc, width, stage)

	def returned(self, u, pc, width, site):
		require(self.frame == (site, frame(u)) and u.reg_read(REGS[0]) == 1)
		self.returns[site] += 1
		self.frame = None


def start(stack, app, panel, volume):
	boards = []
	for original in (True, False):
		b = Browser(app.sections, dict(app.entries), bytes(2048), False)
		resources = b.watch(app, original, panel)
		b.connect(stack, resources, volume, volume.blocks, False)
		b.start(0x5c)
		require(not b.devices and not b.scans and not b.calls)
		b.check()
		boards.append(b)
	compare(boards, "boot")
	send(boards, b"M114\n")
	return boards


def fault(boards, site, index):
	# navigate sets the fault for the first board. Arm both with the
	# same cursor. The actual SDIO interrupt must fail on the same LBA.
	boards[1].target = (site, index)
	result = navigate(boards, site, index, True)
	for b in boards:
		require(b.target is None and not b.watch and b.info is None and b.sector is not None)
		require(b.disk.transfers[b.failure] == (False, b.sector, 1, True))
		require((b.sector, b.failure) == (boards[0].sector, boards[0].failure))
	return result


def normal(boards):
	# Build the directory on each card through ordinary FAT methods.
	# Deleted entries, a long name and skipped records exercise both
	# directions. These calls only prepare and verify the test media.
	populate(boards)
	snapshot = dict(boards[0].disk.blocks)
	rows = records(boards)
	before = [b.visits.copy() for b in boards]
	page(boards, (270, 125), service.PAGE, ROOT, [False, (FOLDER, None)], range(3), (1,), (1, 0, 0), 3)
	page(boards, (30, 65), service.PAGE, FOLDER, rows, range(7), FIRST, (1, 6, 0), 7)
	page(boards, (185, 162), service.NEXT, FOLDER, rows, range(7, 14), SECOND, (8, 13, 1), 14)
	page(boards, (185, 162), service.NEXT, FOLDER, rows, (14, 15), THIRD, (14, 0, 2), 16)
	page(boards, (103, 162), service.PREVIOUS, FOLDER, rows, range(13, 7, -1), SECOND, (8, 13, 1), 7)
	page(boards, (103, 162), service.PREVIOUS, FOLDER, rows, range(7, 0, -1), FIRST, (1, 6, 0), 0)
	for b, initial in zip(boards, before, strict=True):
		visits = b.visits-initial
		require(visits["q5_directory_open"] == len(b.scans) == 32)
		require(visits["q5_directory_read"] == sum(row[2]+1 for row in b.scans))
	path, data = rows[5]
	choose(boards, (261, 70), path)
	selected(boards, rows[5])
	press(boards, OK, 3)
	for b in boards:
		require(b.dialogs == [(service.SELECT, path), (service.START, path)])
		require(b.m.read(FILE) == b.m.read(LOCKS) == VOLUME and b.m.read(FILE+ACTIVE, 1))
		require(not b.m.read(POSITION) and not b.m.read(FILE+OFFSET))
	foreground(boards, "selected file")
	for b in boards:
		require(b.m.read(POSITION) == b.m.read(FILE+OFFSET) == len(data))
	foreground(boards, "end of file")
	for b in boards:
		require(b.uart[-1] == DONE and not b.m.read(FILE+ACTIVE, 1))
		require(b.disk.blocks == snapshot and not b.served.count(2))
	send(boards, b"M22\n")
	for b in boards:
		require(not b.m.read(FILE) and not b.m.read(LOCKS) and b.disk.blocks == snapshot)
	b = boards[0]
	return dict(boots=1, scans=len(b.scans), selections=1, jobs=1, probes=b.probes, sdio=len(b.served))


def verify(sections, entries, raw, offsets):
	app = SimpleNamespace(sections=sections, entries=entries, mapped=MappedJobs(raw, offsets))
	totals, entered, returned = Counter(), Counter(), Counter()
	panel = ControlPanel(app.sections, app.entries)
	cases = [(k, None, None) for k in (1000, 5000, 90000)]+list(CASES)
	for k, site, index in cases:
		v = media(app.sections, app.entries, k) if site else Volume(k, 1, 2048)
		with ExitStack() as stack:
			boards = start(stack, app, panel, v)
			result = fault(boards, site, index) if site else normal(boards)
			a, b = boards
			require(a.scans == b.scans and a.served == b.served and a.masked == b.masked)
			require(a.returns == Counter(row[0] for row in a.scans) and a.frame is None)
			require(all(a.entered[name] for name in CALLERS))
			require(a.chip.access == b.chip.access and not a.inputs and not b.inputs)
			for board in boards:
				board.check()
			totals.update(result)
			entered.update(a.entered)
			returned.update(a.returns)
	require(app.mapped.calls == returned and returned.total() == totals["scans"])
	require(totals["boots"] == 7 and totals["faults"] == 4 and totals["jobs"] == 3)
	require(set(returned) == set(STAGES) and set(entered) == set(CALLERS))
	return dict(totals, callers=dict(entered), requests=dict(returned))
