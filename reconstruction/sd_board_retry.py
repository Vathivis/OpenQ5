"""Delete, recreate and replace the same job while selection dialogs are open."""
from contextlib import ExitStack

from display_leveling import PAGE
from display_print_test import PRINT
from display_prompts import DIALOG
from machine import require
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import (BUFFER, DONE, HANDLE, ROOT, boot, call, directory, folders, media, paint,
	press, scratch, selected, systems_for)
from sd_board_select import DialogBoard, DialogPanel, choose, confirm
from sd_browser_event import SELECTED
from sd_browser_media import MODELS
from sd_files import FILE
from sd_open import CFG, SAMPLE
from sd_position import ACTIVE
import storage_replies as service

OPTIONS = (260, 62)
CHOOSE = (103, 70)
REPLACEMENT = b"G1 X9 Y4\nM400\nM114\n"


def change(boards, path, content):
	with scratch(boards):
		for b in boards:
			require(b.m.string(SELECTED) == path and not b.m.read(LOCKS))
		if content is None:
			call(boards, 0, "fat_unlink", SELECTED)
			m = call(boards, 4, "file_open", HANDLE, SELECTED, 1)
			require(not m.read(HANDLE))
		else:
			# Create new on the first retry and truncate on the second.
			m = call(boards, 0, "file_open", HANDLE, SELECTED, 10 if content else 6)
			require(not m.read(HANDLE+12) and m.read(LOCKS) == VOLUME)
			call(boards, 16, "fat_unlink", SELECTED)
			if content:
				for b in boards:
					b.m.write(BUFFER, content)
				call(boards, 0, "file_write", HANDLE, BUFFER, len(content), DONE)
				require(m.read(DONE) == len(content))
			call(boards, 0, "file_close", HANDLE)
		require(not m.read(LOCKS))
	for b in boards:
		require(b.m.string(SELECTED) == path and not b.m.read(FILE+ACTIVE, 1))
		first, width = b.volume.first, b.volume.width
		require(b.disk.blocks[first] == b.disk.blocks[first+width])


def retry(boards, rows):
	path = rows[1][0]
	for b in boards:
		require(b.dialogs == [(service.SELECT, path)])
		b.dialogs.clear()
		b.answer_path = None
	# Both file progress words are still zero. The options button goes home.
	press(boards, OPTIONS, 1)
	for b in boards:
		require(b.m.read(PRINT+5, 1) == 1 and not b.m.read(LOCKS))
		require(b.m.string(SELECTED) == path)
	root = directory(boards, ROOT, [(CFG, SAMPLE), (MODELS, None)])
	paint(boards, (270, 125), service.PAGE, ROOT, 0, root, 0)
	items = directory(boards, MODELS, rows)
	paint(boards, (102, 65), service.PAGE, MODELS, 0, items[:5], 0)
	press(boards, CHOOSE, 21)
	for b in boards:
		require(b.m.read(DIALOG, 1) == 1 and b.m.string(SELECTED) == path)
		require(not b.dialogs and not b.m.read(LOCKS))


def verify(sections, entries, raw=None, offsets=None):
	volume = media(sections, entries, 1000)
	panel = DialogPanel(sections, entries)
	with ExitStack() as stack:
		boards = boot(stack, systems_for(sections, entries, raw, offsets), panel, volume, DialogBoard)
		rows = folders(boards)
		path = rows[1][0]
		choose(boards, CHOOSE, path)
		change(boards, path, None)
		directory(boards, MODELS, rows[:1]+rows[2:])
		confirm(boards, path, 0)

		# Keep the timer and foreground state. Only the mounted file changes.
		change(boards, path, b"")
		rows[1] = (path, b"")
		retry(boards, rows)
		selected(boards, rows[1])
		confirm(boards, path, 0)

		retry(boards, rows)
		change(boards, path, REPLACEMENT)
		rows[1] = (path, REPLACEMENT)
		directory(boards, MODELS, rows)
		selected(boards, rows[1])
		confirm(boards, path, 1)
		for board in boards:
			require(board.disk.blocks != volume.blocks and board.m.read(PAGE, 1) == 3)
			require(board.m.string(SELECTED) == path and not board.masked)
			require(any(write for write, _, _, _ in board.disk.transfers))
			board.check()
		visits = boards[-1].visits
		require(visits["q5_dialog_screen"] == visits["q5_menu_03"] == visits["q5_menu_01"] == 3)
		require(visits["q5_print_time_reset"] == visits["q5_print_time_start"] == 3)
		board = boards[0]
		return dict(resets=1, commands=4, touches=14, scans=len(board.scans), probes=board.probes,
			dialogs=4, sdio=len(board.served), writes=sum(t[0] for t in board.disk.transfers),
			eeprom=board.chip.access.total())
