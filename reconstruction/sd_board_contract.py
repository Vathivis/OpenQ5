"""Measure FAT records and supply explicit one-record replies to the live browser."""
from collections import Counter
from contextlib import ExitStack
from struct import pack, unpack

from machine import REGS, require
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import (BUFFER, DIR, DONE, HANDLE, INFO, LONG, ROOT, SOURCE, STAGES,
	boot, call, directory, press, scratch, selected, systems_for)
from sd_board_mount import Volume
from sd_board_select import DialogBoard, DialogPanel, choose, confirm
from sd_browser_event import SELECTED
from sd_browser_page import NAMES, REVERSE, ROWS, STATE, TYPES
from sd_browser_start import BASE, COUNT, CURSOR, DEPTH, LEVELS, PATH
from sd_files import FILE
from sd_open import CFG, SAMPLE
import storage_replies as service

FOLDER = b"1:/Bench prints"
OLD = FOLDER+b"/OLD.GCO"
ITEMS = (
	(b"NOTES.TXT", b"Notes"), (b"Z.GCO", b"G28\n"), (b"PART2", None), (b"ignore.bin", b"!"),
	(b"lower.g", b"M114\n"), (b"One job.gcode", b"G1 X3\n"), (b"Fourth.GCO", b"G1 X4\n"),
	(b"GAP.TXT", b"-"), (b"M.GCO", b"M105\n"), (b"Part In Blue.gcode", b"G1 Y1\n"),
	(b"a.gco", b"G1 Y2\n"), (b"TRY.TXT", b"?"), (b"Empty.gcode", b""), (b"B.G", b"G1 Y3\n"),
	(b"TAIL.GCODE", b"G1 X5\n"),
)
# Test choices. The mapped application does not supply a file filter.
SKIP = (0, 3, 7, 11)
FIRST, SECOND, THIRD = (1, 2, 4, 5, 6), (8, 9, 10, 12, 13), (14,)


def create(boards, name, data):
	for b in boards:
		b.m.write(SOURCE, name+b"\0")
	if data is None:
		call(boards, 0, "fat_mkdir", SOURCE)
		return
	call(boards, 0, "file_open", HANDLE, SOURCE, 7)
	if data:
		for b in boards:
			b.m.write(BUFFER, data)
		m = call(boards, 0, "file_write", HANDLE, BUFFER, len(data), DONE)
		require(m.read(DONE) == len(data))
	m = call(boards, 0, "file_close", HANDLE)
	require(not m.read(HANDLE) and not m.read(LOCKS))


def populate(boards):
	with scratch(boards):
		create(boards, FOLDER, None)
		create(boards, OLD, ITEMS[-1][1])
		for base, data in ITEMS[:-1]:
			create(boards, FOLDER+b"/"+base, data)
		# The old entry becomes a deleted slot. The new name needs a long record.
		for b in boards:
			b.m.write(SOURCE, OLD+b"\0")
			b.m.write(BUFFER, FOLDER[2:]+b"/"+ITEMS[-1][0]+b"\0")
		call(boards, 0, "fat_rename", SOURCE, BUFFER)
		call(boards, 4, "file_open", HANDLE, SOURCE, 1)
	for b in boards:
		first = b.volume.first
		require(b.disk.blocks[first] == b.disk.blocks[first+b.volume.width])


def records(boards):
	items = []
	with scratch(boards):
		for b in boards:
			b.m.write(SOURCE, FOLDER+b"\0")
			b.m.write(DIR, b"\x7e"*40)
		m = call(boards, 0, "directory_open", DIR, SOURCE)
		require(m.read(DIR) == VOLUME and m.read(DIR+4, 2) == m.read(VOLUME+6, 2))
		require(not m.read(DIR+6, 2) and m.read(DIR+8) == m.read(DIR+12))
		first = boards[0].disk.blocks[m.read(DIR+16)]
		require(first[:2] == b". " and first[32:34] == b".." and first[64] == 0xe5)
		for index, (base, data) in enumerate((*ITEMS, (None, None))):
			for b in boards:
				b.m.write(INFO, b"\xcd"*24+pack("<II", LONG, 512)+b"\xcd"*4)
				b.m.write(LONG, b"\x7e"*516)
			call(boards, 0, "directory_read", DIR, INFO)
			size, date, time, attr, alias, pointer, capacity = unpack("<IHHB13s2xII", m.cpu.mem_read(INFO, 32))
			require((pointer, capacity) == (LONG, 512) and m.read(INFO+32) == 0xcdcdcdcd)
			require(m.read(DIR+36) == m.read(LONG+512) == 0x7e7e7e7e)
			short, long = alias.split(b"\0", 1)[0], m.string(LONG)
			if base is None:
				require(not short and not long and not m.read(DIR+16))
				require(m.cpu.mem_read(INFO, 9) == b"\xcd"*9)
				break
			require(short and (long or short) == base and len(short) <= 12, index, short, long)
			require((size, date, time, attr) == (len(data or b""), 0, 0, 16 if data is None else 32))
			require(bool(long) == (m.read(DIR+32, 2) != 0xffff))
			require(bool(long) == (index in (5, 6, 9, 12, 14)), index, short, long)
			if index == 0:
				require(m.read(DIR+6, 2) == 4)
			if index == 9:
				require(m.read(DIR+32, 2) == 14 and m.read(DIR+6, 2) == 17)
			items.append((FOLDER+b"/"+(long or short), data))
		require(len(items) == len(ITEMS) and not m.read(LOCKS))
	return items


class ContractBoard(DialogBoard):
	def supply(self, site):
		m = self.m
		if site == service.SELECT and not self.original:
			request = self.u.reg_read(REGS[1])
			require(unpack("<4I", self.u.mem_read(request, 16)) == (FILE, SELECTED, 0, 0))
		if site in STAGES:
			wanted, folder, cursor, count, item = self.inputs[0]
			require(m.read(STATE, 1) == self.prior)
			if not count and site == service.PAGE:
				require(self.u.mem_read(NAMES, 1005) == bytes(1005))
			self.prior = 2 if item is None else int(item is not False)
			if item is False:
				self.inputs.popleft()
				require((site, m.string(PATH), m.read(CURSOR), m.read(ROWS, 1)) == (wanted, folder, cursor, count))
				require(not m.read(COUNT))
				m.write(STATE, 0, 1)
				self.scans.append((site, folder, cursor, count, False))
				return
		super().supply(site)


def page(boards, point, site, folder, items, cursors, visible, level, after):
	reverse = site == service.PREVIOUS
	for b in boards:
		b.prior = 0 if site == service.PAGE else b.m.read(STATE, 1)
		count = 0
		for i in cursors:
			item = None if i == len(items) else items[i]
			if folder == FOLDER and i in SKIP:
				item = False
			b.inputs.append((site, folder, i, count, item))
			count += int(bool(item))
		require(count == len(visible))
	press(boards, point, 2)
	for b in boards:
		m = b.m
		require(m.read(ROWS, 1) == len(visible) and m.read(STATE, 1) == (1 if len(visible) == 5 else 2))
		require(m.read(CURSOR) == after and not m.read(COUNT) and m.read(REVERSE, 1) == reverse)
		require(m.string(PATH) == folder and m.read(DEPTH, 1) == (folder == FOLDER))
		require(b.u.mem_read(LEVELS+12*(folder == FOLDER), 12) == pack("<III", *level))
		labels = [e[1] for e in m.events if e[0] == "browser-label"]
		require(labels == [items[i][0] for i in visible], labels)
		for index, position in enumerate(visible):
			slot = 4-index if reverse else index
			name, data = items[position]
			require(m.read(BASE+24*index, 2) and m.string(NAMES+200*slot) == name)
			require(m.read(TYPES+slot, 1) == (data is None))


def exercise(boards):
	populate(boards)
	snapshot = dict(boards[0].disk.blocks)
	root = directory(boards, ROOT, [(CFG, SAMPLE), (FOLDER, None)])
	rows = records(boards)
	page(boards, (270, 125), service.PAGE, ROOT, root, range(3), (0, 1), (0, 0, 0), 3)
	page(boards, (102, 65), service.PAGE, FOLDER, rows, range(7), FIRST, (1, 6, 0), 7)
	page(boards, (185, 162), service.NEXT, FOLDER, rows, range(7, 14), SECOND, (8, 13, 1), 14)
	page(boards, (185, 162), service.NEXT, FOLDER, rows, (14, 15), THIRD, (14, 0, 2), 16)
	page(boards, (103, 162), service.PREVIOUS, FOLDER, rows, range(13, 7, -1), SECOND, (8, 13, 1), 7)
	page(boards, (103, 162), service.PREVIOUS, FOLDER, rows, range(7, 0, -1), FIRST, (1, 6, 0), 0)
	# The fourth button now points at slot 1. Its padded selection is a full path.
	path, data = rows[5]
	choose(boards, (261, 70), path)
	for b in boards:
		require(b.u.mem_read(SELECTED, 150) == path.ljust(150, b"\0"))
		require(b.m.string(NAMES+200) == path and b.m.string(NAMES+600) != path)
		require(b.m.string(PATH) == FOLDER)
	selected(boards, (path, data))
	confirm(boards, path, 1)
	for b in boards:
		require(b.disk.blocks == snapshot and not b.masked and not b.m.read(LOCKS))
		require(len(b.scans) == 32 and sum(e[-1] is False for e in b.scans) == 7)
		b.check()
	visits = boards[-1].visits
	require(visits["q5_fat_rename"] == 1 and visits["q5_fat_mkdir"] == 2)
	require(visits["q5_directory_open"] == 2 and visits["q5_directory_read"] == 19)
	require(visits["q5_fat_file_info"] == 19 and visits["q5_dialog_screen"] == 1)
	board = boards[0]
	return dict(resets=1, commands=2, touches=8, scans=len(board.scans), probes=board.probes,
		dialogs=len(board.dialogs), sdio=len(board.served), eeprom=board.chip.access.total())


def verify(sections, entries, raw=None, offsets=None):
	require((FILE, SELECTED, LEVELS, DEPTH, REVERSE) ==
		(0x200090e0, 0x20002268, 0x200021a4, 0x2000221c, 0x2000221d))
	require((CURSOR, COUNT, PATH, NAMES, TYPES, ROWS, STATE) ==
		(0x20009574, 0x20009578, 0x2000957c, 0x200095e0, 0x200099c8, 0x200099cd, 0x200099ce))
	panel = DialogPanel(sections, entries)
	totals = Counter()
	for clusters in (1000, 5000, 90000):
		with ExitStack() as stack:
			boards = boot(stack, systems_for(sections, entries, raw, offsets), panel,
				Volume(clusters, 1, 2048), ContractBoard)
			totals.update(exercise(boards))
	return dict(totals)
