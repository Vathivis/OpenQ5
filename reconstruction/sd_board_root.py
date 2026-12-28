"""Supply an empty root result after deletion or a failed directory read."""
from contextlib import ExitStack
from struct import pack

from display_leveling import PAGE
from display_panel_linked import HOME_KEYS, HOME_SMALL, image_counts
from display_resources_linked import ROM
from machine import FLASH, require
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import (DIR, INFO, LONG, ROOT, SOURCE, BrowserPanel, boot, call, directory,
	paint, press, scratch, systems_for)
from sd_board_empty import EmptyBoard, empty_touch
from sd_board_mount import Volume, send
from sd_browser_page import NAMES, ROWS, STATE
from sd_browser_start import CURSOR, DEPTH, MENU, PATH
from sd_open import CFG, SAMPLE
import storage_replies as service


def notice_font(panel):
	# The root notice selects an extra proportional font. Keep all generated
	# character widths, pointers and bitmap patterns in the synthetic page.
	ranges, chars, glyphs = ROM+0xa00, ROM+0xa10, ROM+0xd10
	panel.extra[FLASH+0x6d53c] = pack("<5I4BI", FLASH+0x72259, FLASH+0x723c5,
		FLASH+0x72419, FLASH+0x7241f, 0, 5, 5, 1, 1, ranges)
	panel.extra[ranges] = pack("<HHII", 32, 126, chars, 0)
	panel.extra[chars] = b"".join(pack("<BBBxI", 3+i%3, 3+i%3, 1, glyphs+5*i) for i in range(95))
	panel.extra[glyphs] = bytes((i*37+73) & 0xf8 for i in range(95*5))


def fail(boards):
	with scratch(boards):
		for b in boards:
			b.m.write(SOURCE, ROOT+b"\0")
			b.m.write(INFO, b"\xcd"*24+pack("<II", LONG, 512))
			b.m.write(LONG, b"\x7e"*512)
		# Reading the FAT evicts the root sector cached by the startup probes.
		call(boards, 0xffff, "fat_get", VOLUME, 2)
		call(boards, 0, "directory_open", DIR, SOURCE)
		for b in boards:
			b.failure = len(b.served)
			b.fault = 2
		m = call(boards, 1, "directory_read", DIR, INFO)
		require(not m.read(DIR+16) and m.read(INFO) == 0xcdcdcdcd and m.read(LONG, 1) == 0x7e)
		for b in boards:
			require(b.disk.transfers[-1] == (False, b.volume.root, 1, True))


def delete(boards):
	with scratch(boards):
		for b in boards:
			b.m.write(SOURCE, CFG+b"\0")
		call(boards, 0, "fat_unlink", SOURCE)
	require(directory(boards, ROOT, []) == [])
	for b in boards:
		vol = b.volume
		require(b.disk.blocks[vol.root][0] == 0xe5)
		require(b.disk.blocks[vol.first] == b.disk.blocks[vol.first+vol.width])


def attempt(systems, panel, fault):
	vol = Volume(5000, 1, 2048)
	with ExitStack() as stack:
		boards = boot(stack, systems, panel, vol, EmptyBoard)
		require(directory(boards, ROOT, [(CFG, SAMPLE)]) == [(CFG, SAMPLE)])
		if fault:
			fail(boards)
		else:
			delete(boards)
		# Both cases supply an explicit end marker. The missing provider's
		# choice of how to report a read failure is outside this test.
		before = len(boards[0].disk.transfers)
		for b in boards:
			b.wrap = fault
			b.inputs.append((service.PAGE, ROOT, 0, 0, None))
		draws = boards[-1].visits["q5_proportional_glyph"]
		empty_touch(boards, (270, 125), 1)
		require(boards[-1].visits["q5_proportional_glyph"] == draws+3)
		for b in boards:
			m = b.m
			require(m.read(MENU, 1) == 1 and not m.read(MENU+50, 1))
			require(m.string(PATH) == ROOT and not m.read(DEPTH, 1) and m.read(CURSOR) == 1)
			require(not m.read(ROWS, 1) and m.read(STATE, 1) == 2)
			require(b.u.mem_read(NAMES, 1005) == bytes(1005) and not m.read(LOCKS))
			require(len(b.disk.transfers) == before and not b.calls)
			if fault:
				require(b.samples == [0xfffffc00, 1975, 1976, 1977])
		image_counts(boards[0].m, len(HOME_SMALL), len(HOME_KEYS), 78*104)
		if fault:
			items = directory(boards, ROOT, [(CFG, SAMPLE)])
			paint(boards, (270, 125), service.PAGE, ROOT, 0, items, 0)
			press(boards, (262, 160), 1)
			require(boards[0].disk.blocks == vol.blocks)
		send(boards, b"M114\n")
		require(boards[0].m.read(PAGE, 1) == 1)
		board = boards[0]
		return len(board.scans), board.probes, len(board.served), board.chip.access.total()


def verify(sections, entries, raw=None, offsets=None):
	systems = list(systems_for(sections, entries, raw, offsets))
	panel = BrowserPanel(sections, entries)
	notice_font(panel)
	rows = [attempt(systems, panel, fault) for fault in (False, True)]
	scans, calls, irqs, pins = map(sum, zip(*rows))
	return dict(resets=2, serial=4, touches=4, scans=scans, probes=calls, wait_ticks=6001,
		sdio=irqs, eeprom=pins)
