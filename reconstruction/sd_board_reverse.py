"""Compare two explicit replies when the directory shrinks before a reverse scan."""
from contextlib import ExitStack
from struct import pack

from machine import require
from sd_blocks import LOCKS
from sd_board_browser import (HANDLE, ROOT, SOURCE, boot, call, directory, paint, press, scratch,
	selected, systems_for)
from sd_board_contract import create
from sd_board_mount import Volume
from sd_board_select import CANCEL, DialogBoard, DialogPanel, choose, confirm
from sd_browser_event import SELECTED
from sd_browser_page import NAMES, REVERSE, ROWS, STATE, TYPES
from sd_browser_start import CURSOR, LEVELS, PATH
from sd_open import CFG
import storage_replies as service

JOBS = [(b"1:/J%d.GCO" % i, b"M106 S%d\n" % i) for i in range(10)]
BACK = (103, 162)
FIRST = (21, 65)


def remove(boards, path):
	for b in boards:
		b.m.write(SOURCE, path+b"\0")
	call(boards, 0, "fat_unlink", SOURCE)


class ReverseBoard(DialogBoard):
	def supply(self, site):
		if site != service.PREVIOUS:
			return super().supply(site)
		# There are now only three jobs. Supply skips at the two old indices.
		# Cursor zero occurs twice. The second input terminates the scan.
		i, rows, status, slot = self.inputs.popleft()
		m = self.m
		require(m.read(CURSOR) == i and m.read(ROWS, 1) == rows and m.string(PATH) == ROOT)
		require(m.read(LEVELS) == 5 and m.read(LEVELS+8) == 1 and not m.read(REVERSE, 1))
		m.write(STATE, status, 1)
		if status == 1:
			m.write(NAMES+200*slot, JOBS[i][0]+b"\0")
			m.write(TYPES+slot, 0, 1)
			m.write(ROWS, rows+1, 1)
		self.scans.append((site, i, rows, status, slot))


def shorten(boards, high):
	# The second pass follows Cancel. The menu enters a fresh root scan.
	start = CANCEL if high else (270, 125)
	require(directory(boards, ROOT, JOBS) == JOBS)
	paint(boards, start, service.PAGE, ROOT, 0, JOBS[:5], 0)
	paint(boards, (185, 162), service.NEXT, ROOT, 5, JOBS[5:], 1)
	with scratch(boards):
		for path, _ in JOBS[3:]:
			remove(boards, path)
	require(directory(boards, ROOT, JOBS[:3]) == JOBS[:3])
	snapshot = dict(boards[0].disk.blocks)
	for b in boards:
		require(b.u.mem_read(LEVELS, 12) == pack("<III", 5, 9, 1))
		b.inputs.extend(((4, 0, 0, None), (3, 0, 0, None)))
		for i in range(3):
			b.inputs.append((2-i, i, 1, i+2 if high else i))
		b.inputs.append((0, 3, 2, None))
	press(boards, BACK, 2)
	visible = (0, 1, 2) if high else (9, 8, 0)
	for b in boards:
		m = b.m
		require(m.read(REVERSE, 1) == 1 and m.read(ROWS, 1) == 3 and m.read(STATE, 1) == 2)
		require(not m.read(CURSOR) and b.u.mem_read(LEVELS, 12) == pack("<III", 5, 2, 0))
		require([e[1] for e in m.events if e[0] == "browser-label"] == [JOBS[i][0] for i in visible])
		require([m.string(NAMES+200*(4-i)) for i in range(3)] == [JOBS[i][0] for i in visible])
	# A second backward release is gated by the page number.
	before = len(boards[0].scans)
	press(boards, BACK, 2)
	require(len(boards[0].scans) == before)
	choose(boards, FIRST, JOBS[visible[0]][0])
	if high:
		selected(boards, JOBS[0])
		confirm(boards, JOBS[0][0], 1)
	else:
		with scratch(boards):
			m = call(boards, 4, "file_open", HANDLE, SELECTED, 1)
			require(not m.read(HANDLE) and m.string(SELECTED) == JOBS[9][0])
	for b in boards:
		require(b.disk.blocks == snapshot and not b.m.read(LOCKS) and not b.masked)
		b.check()


def verify(sections, entries, raw=None, offsets=None):
	panel = DialogPanel(sections, entries)
	volume = Volume(5000, 1, 2048)
	with ExitStack() as stack:
		boards = boot(stack, systems_for(sections, entries, raw, offsets), panel, volume, ReverseBoard)
		for high in (False, True):
			with scratch(boards):
				if not high:
					remove(boards, CFG)
				for name, data in (JOBS[3:] if high else JOBS):
					create(boards, name, data)
			shorten(boards, high)
		board = boards[0]
		require(len(board.scans) == 32 and boards[-1].visits["q5_dialog_screen"] == 2)
		require(boards[-1].visits["q5_fat_unlink"] == 15)
		return dict(resets=1, commands=2, touches=11, scans=len(board.scans), probes=board.probes,
			dialogs=len(board.dialogs), sdio=len(board.served), eeprom=board.chip.access.total())
