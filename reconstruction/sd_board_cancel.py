"""Reject a recovery request, cancel the new prompt and restart from retained media."""
from contextlib import ExitStack

from display_leveling import MENU, PAGE
from display_print_test import PRINT
from display_prompts import DIALOG
from machine import REGS, require
from sd_blocks import LOCKS
from sd_board_browser import BUFFER, DONE, HANDLE, BrowserBoard, call, press, scratch
from sd_board_complete import completed
from sd_board_devices import EMPTY, check_dialog
from sd_board_mount import COMMANDS, NAMES, compare, models, save, send
from sd_board_resume import CHAIN, JOB, prepare
from sd_board_select import CANCEL, OK
from sd_board_touch import JobPanel, boot
from sd_browser_event import SELECTED
from sd_files import FILE
from sd_position import ACTIVE, MOUNTED, RECORD
import storage_replies as service


class RecoveryBoard(BrowserBoard):
	sites = (service.RECOVER,)

	def connect(self, *args):
		super().connect(*args)
		self.answers = []
		self.next_answer = None

	def supply(self, site):
		m = self.m
		require(site == service.RECOVER and self.next_answer is not None)
		require(m.read(PAGE, 1) == 21 and m.read(DIALOG, 1) == 2)
		require(m.string(SELECTED) == JOB and not m.read(FILE+ACTIVE, 1))
		if self.original:
			self.u.reg_write(REGS[0], self.next_answer)
		else:
			m.write(self.u.reg_read(REGS[1])+12, self.next_answer)
		self.answers.append(self.next_answer)
		self.next_answer = None


def saved(systems, panel, volume):
	with ExitStack() as stack:
		before = boot(stack, systems, panel, volume)
		sector = save(before)
		for board in before:
			board.check()
		return before, sector


def prompt(stack, systems, panel, before, sector, cls=RecoveryBoard):
	boards = []
	for (code, entries, raw), old in zip(systems, before, strict=True):
		# Supply a retained path, but no mount flag at startup. The mapped
		# caller then offers dialog 2 instead of opening the job on its own.
		image = bytearray(old.eeprom)
		image[0x474:0x494] = JOB.ljust(32, b"\0")
		board = cls(code, entries, image, True, raw)
		board.connect(stack, panel, old.volume, old.disk.blocks, False)
		board.start(0x9c)
		board.check()
		check_dialog(board, old, False, sector)
		require(board.opens == [(p, 1) for p in NAMES] and board.m.string(SELECTED) == JOB)
		boards.append(board)
	compare(boards, "recovery prompt")
	send(boards, b"M114\n")
	require(b"Z:1.000" in boards[0].uart[-1])
	return boards


def failed_read(boards):
	# A separate read of the offered path fails at the first job sector.
	with scratch(boards):
		m = call(boards, 0, "file_open", HANDLE, SELECTED, 1)
		for board in boards:
			board.failure = len(board.served)
			board.fault = 2
			board.m.write(BUFFER, b"\x7e"*512)
		call(boards, 1, "file_read", HANDLE, BUFFER, 512, DONE)
		require(not m.read(DONE) and m.read(HANDLE+6, 1) & 0x80)
		require(m.cpu.mem_read(BUFFER, 512) == b"\x7e"*512)
		call(boards, 0, "file_close", HANDLE)
		require(not m.read(LOCKS) and not m.read(HANDLE))
	for board in boards:
		vol = board.volume
		require(board.disk.transfers[-1] == (False, vol.data+vol.size*(CHAIN[0]-2), 1, True))
		require(board.served[-1] == 2 and not board.answers)


def reject(boards):
	count = len(boards[0].served)
	initial = bytes(boards[0].eeprom)
	for board in boards:
		board.next_answer = 0
	press(boards, OK, 21)
	for board in boards:
		m = board.m
		require(board.answers == [0] and len(board.served) == count)
		require(m.read(DIALOG, 1) == 2 and m.read(MENU, 2) == 0x1501 and m.read(MENU+50, 1) == 1)
		require(m.string(SELECTED) == JOB and not m.read(FILE) and not m.read(LOCKS))
		require(not m.read(FILE+MOUNTED, 1) and not m.read(PRINT+5, 1))
		require(board.eeprom == initial and m.read(RECORD, 1) == 0xa8)
	require(boards[-1].visits["q5_dialog_screen"] == 2 and not boards[-1].visits["q5_resume_print"])


def cancel(boards):
	before = len(boards[0].disk.transfers)
	access = boards[0].chip.access.copy()
	access["write", 0x44c] += 1
	press(boards, CANCEL, 1)
	for board in boards:
		m, vol, blocks = board.m, board.volume, board.disk.blocks
		require(board.answers == [0] and board.chip.access == access)
		require(m.read(RECORD, 1) == board.eeprom[0x44c] == 0xa9)
		require(not m.read(FILE) and not m.read(LOCKS) and not m.read(FILE+ACTIVE, 1))
		require(not board.masked and blocks[vol.root][32] == 0xe5)
		require(blocks[vol.root][64:] == vol.blocks[vol.root][64:])
		require(blocks[vol.first] == blocks[vol.first+vol.width] == vol.blocks[vol.first])
		for cluster in CHAIN:
			for i in range(vol.size):
				sector = vol.data+(cluster-2)*vol.size+i
				require(blocks[sector] == vol.blocks[sector])
		writes = [s for w, s, _, _ in board.disk.transfers[before:] if w]
		require(writes == [vol.root, vol.first, vol.first+vol.width, vol.base+1], writes)
	require(boards[-1].visits["q5_fat_unlink"] == 1)


def verify(sections, entries, raw=None, offsets=None):
	systems = list(models(sections, entries, raw, offsets))
	panel = JobPanel(sections, entries)
	panel.extra.update(EMPTY)
	volume, _, _ = prepare(90000, 1, 2048)
	before, sector = saved(systems, panel, volume)
	with ExitStack() as stack:
		boards = prompt(stack, systems, panel, before, sector)
		failed_read(boards)
		reject(boards)
		cancel(boards)
	with ExitStack() as stack:
		after = completed(stack, systems, panel, boards)
	groups = before, boards, after
	return dict(resets=len(groups), commands=len(COMMANDS)+2, touches=2, probes=boards[0].probes,
		rejected=len(boards[0].answers), sdio=sum(len(g[0].served) for g in groups),
		eeprom=sum(g[0].chip.access.total() for g in groups))
