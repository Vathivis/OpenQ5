"""Observe the retained job length after reopening a shorter or longer file."""
from contextlib import ExitStack

from display_leveling import PAGE
from machine import require
from sd_blocks import LOCKS, VOLUME
from sd_board_complete import foreground
from sd_board_mount import models, send
from sd_board_resume import DONE, FAN
from sd_board_select import DialogPanel
from sd_board_swap import LENGTH, ORIGINAL, REPLACED, begin, card, check_attempts, fault
from sd_files import FILE, POSITION
from sd_position import ACTIVE, OFFSET, RECORD
from sd_scan import PENDING


def attempt(systems, panel, shorter):
	vol = card(ORIGINAL)
	new = REPLACED[:9] if shorter else REPLACED+b"M105\n"
	replacement = card(new, 8)
	with ExitStack() as stack:
		boards = begin(stack, systems, panel, vol, ORIGINAL)
		count = boards[-1].visits["q5_dispatch_command"]
		initial = bytes(boards[0].eeprom)
		start = fault(boards, [replacement], [])
		foreground(boards, ("replace", len(new)))
		reads = [(False, vol.data+3, 1, True)]
		mount = [(False, n, 1, False) for n in replacement.mount_reads()]
		data = (False, vol.data+6, 1, False)
		reads.extend([*mount, data])
		check_attempts(boards, start, [replacement], reads)
		for b in boards:
			m = b.m
			require(m.read(FILE+12) == len(new) and m.read(LENGTH) == len(ORIGINAL))
			require(m.read(POSITION) == m.read(FILE+OFFSET) == 9)
			require(b.uart[-1] == b"Fanspeed:73\r\n" and m.read(FAN, 1) == 73)
			require(not b.retries and m.read(FILE+ACTIVE, 1) == 1)
		require(boards[-1].visits["q5_dispatch_command"] == count+1)

		if shorter:
			# The job counter still expects five bytes. The next foreground
			# pass reaches a fresh retry, even after reopening at the new EOF.
			for b in boards:
				b.cards.append(replacement)
				b.answers.append(False)
			foreground(boards, "physical EOF before old length")
			check_attempts(boards, start, [replacement]*2, reads+mount+[data])
			for b in boards:
				require(b.retries == [(VOLUME, VOLUME, 9, 9, 0, len(ORIGINAL))], b.retries)
				require(not b.uart[-1] and b.eeprom == initial)
				require(b.m.read(POSITION) == b.m.read(FILE+OFFSET) == len(new))
		else:
			foreground(boards, "M114")
			for b in boards:
				require(b"X:0.00 Y:0.00 Z:0.000" in b.uart[-1])
			foreground(boards, "old length before physical EOF")
			for b in boards:
				require(b.uart[-1] == DONE and not b.retries)
				require(b.m.read(POSITION) == b.m.read(FILE+OFFSET) == len(ORIGINAL))
				require(b.m.read(RECORD, 1) == b.eeprom[0x44c] == 0xa9)

		dispatched = boards[-1].visits["q5_dispatch_command"]-count
		require(dispatched == 2-shorter)
		send(boards, b"M114\n")
		for b in boards:
			m = b.m
			require(b"X:0.00 Y:0.00 Z:0.000" in b.uart[-1])
			require(not m.read(FILE+ACTIVE, 1) and not m.read(PENDING, 1))
			require(m.read(LOCKS) == VOLUME and m.read(PAGE, 1) == 3)
			require(m.read(FILE+12) == len(new) and m.read(LENGTH) == len(ORIGINAL))
			require(b.disk.blocks == replacement.blocks)
			b.check()
		require(boards[-1].visits["q5_dispatch_command"] == count+dispatched+1)
		return dispatched, len(boards[0].served), boards[0].chip.access.total()


def verify(sections, entries, raw=None, offsets=None):
	systems = list(models(sections, entries, raw, offsets))
	panel = DialogPanel(sections, entries)
	steps, irqs, pins = zip(*(attempt(systems, panel, shorter) for shorter in (True, False)))
	return dict(resets=2, serial=6, touches=6, swaps=3, cancellations=1, dispatched=steps,
		sdio=sum(irqs), eeprom=sum(pins))
