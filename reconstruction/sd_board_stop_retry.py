"""Stop a pending partial line at the retry request, then return to serial input."""
from contextlib import ExitStack

from display_leveling import PAGE
from display_print_test import PRINT
from machine import require
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import call, scratch
from sd_board_complete import foreground
from sd_board_mount import models, send
from sd_board_partial import OLD, seek
from sd_board_resume import FAN, JOB
from sd_board_select import DialogPanel
from sd_board_swap import LENGTH, begin, card, check_attempts, fault
from sd_browser_event import SELECTED
from sd_files import FILE, POSITION
from sd_position import ACTIVE, OFFSET, RECORD
from sd_scan import HEAD, PENDING


def stopped(board, missing, initial, writes):
	m = board.m
	require(not m.read(FILE+ACTIVE, 1) and not m.read(PENDING, 1))
	require(not m.read(HEAD+2, 2) and m.read(LENGTH) == len(OLD))
	require(m.string(SELECTED) == JOB and m.read(FILE+OFFSET) == 512)
	require(m.read(POSITION) == (512 if missing else 0))
	require(m.read(FILE) == m.read(LOCKS) == (0 if missing else VOLUME))
	require(m.read(PAGE, 1) == 3 and m.read(PRINT+5, 1) == 1 and not m.read(FAN, 1))
	require(m.read(RECORD, 1) == initial[0x44c] and board.eeprom == initial)
	require(board.chip.access == writes)


def attempt(systems, panel, missing):
	vol = card(OLD)
	replacement = card(None if missing else b"")
	with ExitStack() as stack:
		boards = begin(stack, systems, panel, vol, OLD)
		seek(boards)
		start = fault(boards, [replacement], [False])
		count = boards[-1].visits["q5_dispatch_command"]
		initial = bytes(boards[0].eeprom)
		writes = boards[0].chip.access.copy()
		foreground(boards, ("stop retry", missing))
		reads = [(False, vol.first, 1, True)]
		reads.extend((False, sector, 1, False) for sector in replacement.mount_reads())
		check_attempts(boards, start, [replacement], reads)
		expected = (0, 0, 512, 512, 5, len(OLD)) if missing else (VOLUME, VOLUME, 0, 512, 0, len(OLD))
		for board in boards:
			require(board.retries == [expected] and not board.uart[-1])
			stopped(board, missing, initial, writes)
		require(boards[-1].visits["q5_dispatch_command"] == count)
		send(boards, b"M114\n")
		for board in boards:
			stopped(board, missing, initial, writes)
			require(b"X:0.00 Y:0.00 Z:0.000" in board.uart[-1])
			require(board.disk.transfers[start:] == reads)
		require(boards[-1].visits["q5_dispatch_command"] == count+1)
		# No active job remains. The empty file still holds its open handle.
		with scratch(boards):
			m = call(boards, 9 if missing else 0, "file_close", FILE)
			require(not m.read(FILE) and not m.read(LOCKS))
		return len(boards[0].served), boards[0].chip.access.total()


def verify(sections, entries, raw=None, offsets=None):
	systems = list(models(sections, entries, raw, offsets))
	panel = DialogPanel(sections, entries)
	irqs, pins = zip(*(attempt(systems, panel, missing) for missing in (True, False)))
	return dict(resets=2, serial=6, touches=6, cancellations=2, sdio=sum(irqs), eeprom=sum(pins))
