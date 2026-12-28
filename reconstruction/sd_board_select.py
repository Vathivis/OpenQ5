"""Cancel a file dialog and confirm a different measured path on the live panel."""
from contextlib import ExitStack
from struct import pack

from display_leveling import MENU, PAGE, UI
from display_panel_linked import HOME_KEYS, HOME_SMALL, image_counts, test_flash
from display_print_test import PRINT
from display_prompts import DIALOG
from machine import FLASH, REGS, require
from sd_blocks import LOCKS
from sd_board_browser import (ICONS, ROOT, STAGES, BrowserBoard, BrowserPanel, boot, directory,
	folders, media, paint, press, selected, send, systems_for)
from sd_browser_event import SELECTED
from sd_browser_media import MODELS, models
from sd_browser_start import DEPTH, PATH
from sd_files import FILE
from sd_open import CFG, SAMPLE
from sd_position import ACTIVE
import storage_replies as service

PRINT_KEYS = (0x2ea3c, 0x2ea4c, 0x2ea64, 0x2ea7c, 0x2eab8, 0x2eacc)
CANCEL, OK = (210, 142), (100, 142)


class DialogPanel(BrowserPanel):
	def __init__(self, sections, entries):
		super().__init__(sections, entries)
		self.extra.update({FLASH+0x2e5f0: b"\0", FLASH+0x2ea94: b"%d%d:%d%d:%d%d %.1f\0",
			FLASH+0x2eab0: b"%d/%d\0", FLASH+0x2e86c: b"%u\0", FLASH+0x2e9e4: b"%u\0"})
		icons = [(name, 32, 35) for name in HOME_SMALL]
		icons.extend((name, 78, 104) for name in HOME_KEYS+ICONS+PRINT_KEYS)
		self.files = test_flash(self.extra, icons, 0)
		self.files.update({0: pack("<I", 0xaa558761), 0x600000: bytes(4)})


class DialogBoard(BrowserBoard):
	sites = (*STAGES, service.SELECT, service.START)

	def connect(self, *args):
		super().connect(*args)
		self.dialogs = []
		self.answer_path = None

	def supply(self, site):
		if site in STAGES:
			return super().supply(site)
		path = self.m.string(SELECTED)
		require(self.answer_path == path and self.m.read(PAGE, 1) == 3)
		require(self.m.read(PRINT+5, 1) and self.m.read(UI+0x1e4) == self.m.read(UI+0x1e8) == 100)
		if site == service.SELECT:
			if self.original:
				self.u.reg_write(REGS[0], self.selection_result)
			else:
				self.m.write(self.u.reg_read(REGS[1])+12, self.selection_result)
		else:
			require(self.selection_result and self.dialogs[-1] == (service.SELECT, path))
			require(not self.m.read(DIALOG+1, 1))
		self.dialogs.append((site, path))


def choose(boards, point, path):
	press(boards, point, 21)
	for board in boards:
		m = board.m
		require(m.read(DIALOG, 1) == 1 and m.string(SELECTED) == path)
		require(m.read(DIALOG+12, 2) and m.read(DIALOG+14, 2))
		require(not board.dialogs and not m.read(LOCKS) and not m.read(PRINT+5, 1))


def confirm(boards, path, result):
	start = len(boards[0].disk.transfers)
	for board in boards:
		board.answer_path = path
		board.selection_result = result
	press(boards, OK, 3)
	expected = [(service.SELECT, path)]
	if result:
		expected.append((service.START, path))
	for board in boards:
		m = board.m
		require(board.dialogs == expected and m.string(SELECTED) == path)
		require(m.read(MENU, 1) == 3 and not m.read(MENU+50, 1))
		require(m.read(PRINT+5, 1) == 1 and not m.read(FILE+ACTIVE, 1))
		require(m.read(UI+0x1e4) == m.read(UI+0x1e8) == 100 and not m.read(LOCKS))
		require(len(board.disk.transfers) == start)
	# All four icons are painted during the release, before the next poll.
	image_counts(boards[0].m, len(HOME_KEYS+HOME_SMALL+ICONS), 4, 78*104)
	send(boards, b"M114\n")
	for board in boards:
		require(board.m.read(PAGE, 1) == 3 and board.m.read(PRINT+5, 1))
		require(not board.m.read(FILE+ACTIVE, 1) and not board.m.read(LOCKS))
		require(len(board.disk.transfers) == start and board.dialogs == expected)
	image_counts(boards[0].m, len(HOME_KEYS+HOME_SMALL+ICONS), 4, 0)


def verify(sections, entries, raw=None, offsets=None):
	volume = media(sections, entries, 5000)
	panel = DialogPanel(sections, entries)
	with ExitStack() as stack:
		boards = boot(stack, systems_for(sections, entries, raw, offsets), panel, volume, DialogBoard)
		rows = folders(boards)
		choose(boards, (103, 70), rows[1][0])
		# Cancel calls menu_back, which enters menu_02 at the root again.
		root = directory(boards, ROOT, [(CFG, SAMPLE), (MODELS, None)])
		paint(boards, CANCEL, service.PAGE, ROOT, 0, root, 0)
		for board in boards:
			m = board.m
			require(not board.dialogs and m.string(PATH) == ROOT and not m.read(DEPTH, 1))
			require(m.string(SELECTED) == rows[1][0] and not m.read(PRINT+5, 1))
		rows = directory(boards, MODELS, models())
		paint(boards, (102, 65), service.PAGE, MODELS, 0, rows[:5], 0)
		choose(boards, (182, 70), rows[2][0])
		selected(boards, rows[2])
		confirm(boards, rows[2][0], 1)
		for board in boards:
			require(board.disk.blocks == volume.blocks and not board.masked)
			board.check()
		visits = boards[-1].visits
		require(visits["q5_dialog_screen"] == 2 and visits["q5_menu_03"] == 1)
		require(visits["q5_print_time_reset"] == visits["q5_print_time_start"] == 1)
		board = boards[0]
		return dict(resets=1, commands=2, touches=7, scans=len(board.scans), probes=board.probes,
			dialogs=len(board.dialogs), sdio=len(board.served), eeprom=board.chip.access.total())
