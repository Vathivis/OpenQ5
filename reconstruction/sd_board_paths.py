"""Check the browser and dialog path limits using real directory names and short aliases."""
from contextlib import ExitStack
from struct import pack

from display_prompts import DIALOG
from machine import REGS, require
from sd_blocks import LOCKS
from sd_board_browser import (BUFFER, DIR, DONE, HANDLE, INFO, LONG, ROOT, SOURCE, WRAPPED, boot,
	call, directory, paint, scratch, selected, systems_for)
from sd_board_contract import create
from sd_board_empty import EmptyBoard, empty_touch
from sd_board_mount import Volume
from sd_board_select import CANCEL, DialogBoard, DialogPanel, choose, confirm
from sd_browser_event import SELECTED
from sd_browser_page import NAMES
from sd_browser_start import CURSOR, DEPTH, LEVELS, PATH
from sd_open import CFG
import storage_replies as service

FOLDER = b"1:/Folder "+b"D"*89
LENGTHS = (31, 32, 33, 98, 99)
FIRST = (21, 65)
BUTTONS = ((103, 70), (182, 70), (261, 70), (22, 162))


def records():
	result = [(FOLDER, None)]
	for length in LENGTHS:
		base = b"1:/Print %02d " % length
		path = base.ljust(length-6, b"x")+b".gcode"
		require(len(path) == length)
		result.append((path, b"M106 S%d\n" % length))
	return result


def variants(boards, paths):
	# A capacity equal to the name length leaves no space for NUL.
	aliases = []
	with scratch(boards):
		for b in boards:
			b.m.write(SOURCE, ROOT+b"\0")
		call(boards, 0, "directory_open", DIR, SOURCE)
		for extra in (1, 0, None):
			if aliases:
				m = call(boards, 0, "directory_read", DIR, 0)
				require(not m.read(DIR+6, 2))
			for i, (path, data) in enumerate(paths):
				base = path[3:]
				size = 0 if extra is None else len(base)+extra
				for b in boards:
					b.m.write(INFO, b"\xcd"*24+pack("<II", LONG, size))
					b.m.write(LONG, b"\x7e"*512)
				m = call(boards, 0, "directory_read", DIR, INFO)
				short = m.string(INFO+9)
				require(0 < len(short) <= 12 and short != base)
				require(m.read(INFO) == len(data or b"") and m.read(INFO+8, 1) == (16 if data is None else 32))
				require(m.read(LONG+size) == 0x7e7e7e7e and m.read(INFO+28) == size)
				if extra == 1:
					require(m.string(LONG) == base)
					aliases.append((ROOT+b"/"+short, data))
				else:
					require(aliases[i] == (ROOT+b"/"+short, data))
					if extra == 0:
						require(not m.string(LONG))
					else:
						require(m.cpu.mem_read(LONG, 512) == b"\x7e"*512)
			m = call(boards, 0, "directory_read", DIR, INFO)
			require(not m.string(INFO+9) and not m.read(DIR+16))
		require(len(set(path for path, _ in aliases)) == len(paths))
	return aliases


def open_paths(boards, items):
	require(directory(boards, items[0][0], []) == [])
	with scratch(boards):
		for path, data in items[1:]:
			for b in boards:
				b.m.write(SOURCE, path+b"\0")
			m = call(boards, 0, "file_open", HANDLE, SOURCE, 1)
			require(m.read(HANDLE+12) == len(data))
			call(boards, 0, "file_read", HANDLE, BUFFER, 512, DONE)
			require(m.read(DONE) == len(data) and m.cpu.mem_read(BUFFER, len(data)) == data)
			call(boards, 0, "file_close", HANDLE)
			require(not m.read(LOCKS))


class NameBoard(EmptyBoard, DialogBoard):
	def connect(self, *args):
		super().connect(*args)
		self.captions = []
		self.at(self.entries["q5_caption_text"], self.caption)

	def caption(self, u, pc, width, user):
		address = u.reg_read(REGS[1])
		if address in (SELECTED+3, WRAPPED+3):
			require(u.reg_read(REGS[0]) & 0xffff == self.m.read(DIALOG+10, 2))
			self.captions.append((address, self.m.string(address)))

	def supply(self, site):
		# The child page clears its own slots before it requests the first record.
		if site == service.PAGE and self.m.read(DEPTH, 1):
			require(self.u.mem_read(PATH, 100) == FOLDER+b"\0")
			require(self.u.mem_read(NAMES, 1000) == bytes(1000))
		super().supply(site)


def child(boards, rows):
	for b in boards:
		b.inputs.append((service.PAGE, FOLDER, 0, 0, None))
		for i, entry in enumerate(rows):
			b.inputs.append((service.PAGE, ROOT, i, i, entry))
	empty_touch(boards, FIRST, 2)
	for b in boards:
		m = b.m
		require(m.string(PATH) == ROOT and m.read(CURSOR) == 5 and not m.read(DEPTH, 1))
		require(b.u.mem_read(LEVELS, 24) == pack("<III", 0, 4, 0)+bytes(12))
		require(m.string(NAMES) == FOLDER and not b.captions)


def check_name(boards, point, entry):
	path, data = entry
	require(3 < len(path) <= 98)
	old = [bytes(b.u.mem_read(WRAPPED, 104)) for b in boards]
	choose(boards, point, path)
	for b, initial in zip(boards, old, strict=True):
		require(b.u.mem_read(SELECTED, 150) == path.ljust(150, b"\0"))
		if len(path) > 32:
			wrapped = path[:32]+b"\n"+path[32:]
			require(b.u.mem_read(WRAPPED, 104) == wrapped.ljust(100, b"\0")+initial[100:])
			require(b.captions == [(WRAPPED+3, wrapped[3:])])
		else:
			require(b.u.mem_read(WRAPPED, 104) == initial)
			require(b.captions == [(SELECTED+3, path[3:])])
		b.captions.clear()
	selected(boards, (path, data))


def verify(sections, entries, raw=None, offsets=None):
	volume = Volume(90000, 1, 2048)
	panel = DialogPanel(sections, entries)
	paths = records()
	require(len(FOLDER) == 99 and NAMES == PATH+100 and WRAPPED+100 == 0x2000c9c8)
	with ExitStack() as stack:
		boards = boot(stack, systems_for(sections, entries, raw, offsets), panel, volume, NameBoard)
		with scratch(boards):
			for b in boards:
				b.m.write(SOURCE, CFG+b"\0")
			call(boards, 0, "fat_unlink", SOURCE)
			for path, data in paths:
				create(boards, path, data)
		snapshot = dict(boards[0].disk.blocks)
		aliases = variants(boards, paths)
		open_paths(boards, paths)
		open_paths(boards, aliases)
		rows = paths[:5]
		paint(boards, (270, 125), service.PAGE, ROOT, 0, rows, 0)
		child(boards, rows)
		for point, entry in zip(BUTTONS, rows[1:], strict=True):
			check_name(boards, point, entry)
			paint(boards, CANCEL, service.PAGE, ROOT, 0, rows, 0)
		# Supply a measured short name for the 99-byte file. It fits in the dialog.
		paint(boards, (185, 162), service.NEXT, ROOT, 5, aliases[5:], 1)
		check_name(boards, FIRST, aliases[5])
		confirm(boards, aliases[5][0], 1)
		for b in boards:
			require(b.disk.blocks == snapshot and not b.masked and not b.captions)
			require(len(b.scans) == 33 and not b.m.read(LOCKS))
			b.check()
		visits = boards[-1].visits
		require(visits["q5_directory_open"] == 3 and visits["q5_directory_read"] == 25)
		require(visits["q5_dialog_screen"] == 5 and visits["q5_browser_page"] == 7)
		board = boards[0]
		return dict(resets=1, commands=2, touches=13, scans=len(board.scans), probes=board.probes,
			dialogs=len(board.dialogs), sdio=len(board.served), wait_ticks=3000, eeprom=board.chip.access.total())
