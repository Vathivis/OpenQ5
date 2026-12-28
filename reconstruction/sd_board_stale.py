"""Check which browser buttons still work after an empty next-page input."""
from contextlib import ExitStack
from struct import pack

from display_leveling import PAGE
from machine import require
from sd_blocks import LOCKS
from sd_board_browser import (DIR, INFO, LONG, ROOT, SOURCE, BrowserPanel, boot, call, directory,
	folders, media, paint, press, scratch, selected, systems_for)
from sd_board_mount import send
from sd_board_select import CANCEL, DialogBoard, choose
from sd_browser_event import SELECTED
from sd_browser_media import BOX, MODELS
from sd_browser_page import NAMES, ROWS, STATE
from sd_browser_start import BASE, CURSOR, LEVELS, PATH, WINDOW
from sd_open import CFG, SAMPLE
import storage_replies as service


def broken_link(boards, rows):
	with scratch(boards):
		for b in boards:
			b.m.write(SOURCE, MODELS+b"\0")
		m = call(boards, 0, "directory_open", DIR, SOURCE)
		for index, (path, _) in enumerate(rows[:6]):
			for b in boards:
				b.m.write(INFO, b"\xcd"*24+pack("<II", LONG, 512))
				b.m.write(LONG, b"\x7e"*512)
			if index < 5:
				call(boards, 0, "directory_read", DIR, INFO)
				require(path == MODELS+b"/"+(m.string(LONG) or m.string(INFO+9)))
				continue
			require(path == BOX and m.read(DIR+6, 2) == 15)
			sector = m.read(DIR+16)
			for b in boards:
				b.failure = len(b.served)
				b.fault = 2
			call(boards, 1, "directory_read", DIR, INFO)
			# The output was filled before the failing attempt to advance.
			require(m.string(INFO+9) == b"BOX" and not m.string(LONG) and m.read(INFO+8, 1) == 16)
			require(m.read(DIR+6, 2) == 15 and m.read(DIR+16) == sector+1)
			for b in boards:
				require(b.disk.transfers[-1] == (False, b.volume.first, 1, True))


def page_state(m):
	return (m.read(WINDOW, 2), [m.read(BASE+i*24, 2) for i in range(5)], bytes(m.cpu.mem_read(NAMES, 1005)))


def empty_next(boards):
	initial = page_state(boards[0].m)
	require(all(initial[1]))
	before = boards[-1].visits["q5_display_file_name"]
	for b in boards:
		# Supply a separate end marker without changing the existing row buffers.
		b.inputs.append((service.NEXT, MODELS, 5, 0, None))
	press(boards, (185, 162), 2)
	for b in boards:
		m = b.m
		require(m.read(CURSOR) == 6 and not m.read(ROWS, 1) and m.read(STATE, 1) == 2)
		require(m.read(LEVELS+16) == m.read(LEVELS+20) == 0)
		require(page_state(m) == initial and m.string(PATH) == MODELS)
		require(b.scans[-1] == (service.NEXT, MODELS, 5, 0, None))
	count = len(boards[0].scans)
	press(boards, (185, 162), 2)
	require(len(boards[0].scans) == count and page_state(boards[0].m) == initial)
	require(boards[-1].visits["q5_display_file_name"] == before)


def verify(sections, entries, raw=None, offsets=None):
	vol = media(sections, entries)
	panel = BrowserPanel(sections, entries)
	with ExitStack() as stack:
		boards = boot(stack, systems_for(sections, entries, raw, offsets), panel, vol, DialogBoard)
		rows = folders(boards)
		broken_link(boards, rows)
		empty_next(boards)
		# Despite the zero row count, the visible second button is still live.
		choose(boards, (104, 70), rows[1][0])
		selected(boards, rows[1])
		root = directory(boards, ROOT, [(CFG, SAMPLE), (MODELS, None)])
		paint(boards, CANCEL, service.PAGE, ROOT, 0, root, 0)
		require(directory(boards, MODELS, rows) == rows)
		paint(boards, (102, 65), service.PAGE, MODELS, 0, rows[:5], 0)
		paint(boards, (185, 162), service.NEXT, MODELS, 5, rows[5:10], 1)
		send(boards, b"M114\n")
		for b in boards:
			require(b.m.read(PAGE, 1) == 2 and b.m.string(NAMES) == BOX)
			require(b.m.string(SELECTED) == rows[1][0] and not b.m.read(LOCKS))
			require(b.disk.blocks == vol.blocks and not b.dialogs and b.served.count(2) == 1)
			b.check()
		board = boards[0]
		return dict(resets=1, serial=2, touches=8, scans=len(board.scans), probes=board.probes,
			sdio=len(board.served), eeprom=board.chip.access.total())
