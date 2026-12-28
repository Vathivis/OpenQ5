"""Compare the pending line and both offsets after a missing or empty retry."""
from contextlib import ExitStack

from machine import require
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import call, scratch
from sd_board_complete import foreground
from sd_board_mount import compare, models
from sd_board_resume import DONE, FAN
from sd_board_select import DialogPanel
from sd_board_swap import LENGTH, begin, card, check_attempts, fault
from sd_files import FILE, POSITION
from sd_position import ACTIVE, OFFSET, RECORD

START = 507
PREFIX = b";".ljust(START-1, b"x")+b"\n"
OLD = PREFIX+b"M106 S17\n     M114\n"
NEW = PREFIX+b"     M106 S73\nM114\n"


def seek(boards):
	with scratch(boards):
		m = call(boards, 0, "file_seek", FILE, START)
		require(m.read(POSITION) == START and not m.read(FILE+OFFSET))
	for board in boards:
		board.m.write(FILE+OFFSET, START)
		require(board.disk.transfers[-1] == (False, board.volume.data+3, 1, False))
	compare(boards, "resume five bytes before the sector boundary")


def attempt(systems, panel, missing):
	vol = card(OLD)
	replacement = card(NEW, 8)
	cards = [card(None if missing else b""), replacement]
	with ExitStack() as stack:
		boards = begin(stack, systems, panel, vol, OLD)
		seek(boards)
		start = fault(boards, cards, [True])
		count = boards[-1].visits["q5_dispatch_command"]
		foreground(boards, ("replace in partial command", missing))
		reads = [(False, vol.first, 1, True)]
		for change in cards:
			reads.extend((False, n, 1, False) for n in change.mount_reads())
		if missing:
			reads.append((False, vol.data+6, 1, False))
		reads.extend([(False, vol.first, 1, False), (False, vol.data+7, 1, False)])
		check_attempts(boards, start, cards, reads)
		expected = (0, 0, 512, 512, 5, len(OLD)) if missing else (VOLUME, VOLUME, 0, 512, 0, len(OLD))
		for b in boards:
			m = b.m
			require(b.retries == [expected], b.retries)
			require(m.read(FILE+16) == 8 and m.read(FILE+12) == m.read(LENGTH) == len(NEW))
			require(m.read(POSITION) == 521 and m.read(FILE+OFFSET) == 521+5*missing)
			require(b.uart[-1] == b"Fanspeed:73\r\n" and m.read(FAN, 1) == 73)
		require(boards[-1].visits["q5_dispatch_command"] == count+1)
		# Only the empty-file attempt cleared the buffered length before
		# seeking into the replacement. Its two positions are still equal.
		if not missing:
			foreground(boards, "remaining M114")
			for b in boards:
				require(b"X:0.00 Y:0.00 Z:0.000" in b.uart[-1])
				require(b.m.read(POSITION) == b.m.read(FILE+OFFSET) == len(NEW))
		foreground(boards, "end after replacement")
		for b in boards:
			m = b.m
			require(b.uart[-1] == DONE and not m.read(FILE+ACTIVE, 1))
			require(m.read(RECORD, 1) == b.eeprom[0x44c] == 0xa9 and m.read(LOCKS) == VOLUME)
			require(m.read(POSITION) == len(NEW)-5*missing and m.read(FILE+OFFSET) == len(NEW))
			require(b.disk.blocks == replacement.blocks)
			b.check()
		dispatched = boards[-1].visits["q5_dispatch_command"]-count
		require(dispatched == 2-missing)
		return dispatched, len(boards[0].served), boards[0].chip.access.total()


def verify(sections, entries, raw=None, offsets=None):
	require(len(PREFIX) == START and len(OLD) == len(NEW) == 526)
	systems = list(models(sections, entries, raw, offsets))
	panel = DialogPanel(sections, entries)
	steps, irqs, pins = zip(*(attempt(systems, panel, missing) for missing in (True, False)))
	return dict(resets=2, serial=4, touches=6, swaps=4, retries=2, dispatched=steps,
		sdio=sum(irqs), eeprom=sum(pins))
