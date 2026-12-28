"""Run the linked scanner on generated directories, without supplying any scan results."""
from contextlib import ExitStack
from pathlib import Path

import build
from machine import REGS, require
from provider_test import LinkedResponses
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import ROOT, STAGES, boot, call, paint, press, scratch, selected, systems_for
from sd_board_contract import FIRST, FOLDER, SECOND, THIRD, create, page, populate, records
from sd_board_mount import Volume
from sd_board_reverse import BACK, FIRST as TOP_LEFT, JOBS, remove
from sd_board_select import DialogBoard, DialogPanel, choose, OK
from sd_board_complete import foreground
from sd_board_resume import DONE
from sd_position import ACTIVE, OFFSET, RECORD
from sd_files import FILE, POSITION
from sd_browser_event import SELECTED
from sd_browser_page import NAMES, REVERSE, ROWS, STATE, TYPES
from sd_browser_start import COUNT, CURSOR, LEVELS, PATH
from sd_open import CFG
import storage_replies as service


class LinkedBrowser(LinkedResponses, DialogBoard):
	executable = "browser_provider.elf"

	def connect(self, *args):
		super().connect(*args)
		# Registration is done in C, before the first firmware file probe.
		self.request = False

	def configuration(self):
		require(self.m.read(0x2000a44c, 1) != 3)

	def stop(self, u, pc, width, stage):
		site = u.reg_read(REGS[0])
		if site in (service.SELECT, service.START):
			self.dialogs.append((site, self.m.string(SELECTED)))
			return
		if site not in STAGES:
			return super().stop(u, pc, width, stage)
		# Observe requests. The processor continues at the first instruction
		# of the linked service with all registers and memory unchanged.
		expected = self.inputs.popleft()
		require(u.reg_read(REGS[1]) == FILE)
		seen = site, self.m.string(PATH), self.m.read(CURSOR), self.m.read(ROWS, 1)
		require(seen == expected[:4], seen, expected[:4])
		self.scans.append(seen)


def exercise(boards, removed):
	b, = boards
	populate(boards)
	snapshot = dict(b.disk.blocks)
	rows = records(boards)
	before = b.visits.copy()
	root = [False, (FOLDER, None)]
	page(boards, (270, 125), service.PAGE, ROOT, root, range(3), (1,), (1, 0, 0), 3)
	page(boards, (30, 65), service.PAGE, FOLDER, rows, range(7), FIRST, (1, 6, 0), 7)
	page(boards, (185, 162), service.NEXT, FOLDER, rows, range(7, 14), SECOND, (8, 13, 1), 14)
	page(boards, (185, 162), service.NEXT, FOLDER, rows, (14, 15), THIRD, (14, 0, 2), 16)
	page(boards, (103, 162), service.PREVIOUS, FOLDER, rows, range(13, 7, -1), SECOND, (8, 13, 1), 7)
	page(boards, (103, 162), service.PREVIOUS, FOLDER, rows, range(7, 0, -1), FIRST, (1, 6, 0), 0)
	during = b.visits - before
	require(len(b.scans) == during["q5_directory_open"] == 32)
	require(during["q5_directory_read"] == sum(row[2]+1 for row in b.scans))
	choose(boards, (261, 70), rows[5][0])
	selected(boards, rows[5])
	path, data = rows[5]
	if removed:
		# Test a real deletion between the dialog and selection.
		with scratch(boards):
			call(boards, 0, "fat_unlink", SELECTED)
		snapshot = dict(b.disk.blocks)
	count = b.visits["q5_dispatch_command"]
	press(boards, OK, 3)
	m = b.m
	require(b.dialogs == [(service.SELECT, path)]+([] if removed else [(service.START, path)]))
	require(b.disk.blocks == snapshot and not b.calls)
	if removed:
		require(not m.read(FILE) and not m.read(FILE+ACTIVE, 1) and not m.read(LOCKS))
		foreground(boards, "idle after deletion")
		require(b.visits["q5_dispatch_command"] == count)
		return len(b.scans)
	# The file chosen by touch contains a single move. Check both file
	# offsets, the history entry and EOF without writing activation state.
	require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.read(FILE+ACTIVE, 1) == 1)
	require(m.read(FILE+0x45c) == len(data) and not m.read(POSITION) and not m.read(FILE+OFFSET))
	require(m.read(FILE+0x940) == FILE+0x8f0)
	foreground(boards, "first move")
	require(m.read(POSITION) == m.read(FILE+OFFSET) == m.read(FILE+0x8f0) == len(data))
	require(m.read(FILE+0x940) == FILE+0x8f4 and b.visits["q5_dispatch_command"] == count+1)
	foreground(boards, "end of job")
	require(b.uart[-1] == DONE and not m.read(FILE+ACTIVE, 1))
	require(m.read(RECORD, 1) == b.eeprom[0x44c] == 0xa9)
	require(m.read(FILE) == m.read(LOCKS) == VOLUME and b.disk.blocks == snapshot)
	b.check()
	return len(b.scans)


def shortened(boards, keep):
	b, = boards
	with scratch(boards):
		remove(boards, CFG)
		for name, data in JOBS:
			create(boards, name, data)
	paint(boards, (270, 125), service.PAGE, ROOT, 0, JOBS[:5], 0)
	paint(boards, (185, 162), service.NEXT, ROOT, 5, JOBS[5:], 1)
	with scratch(boards):
		for name, _ in JOBS[keep:]:
			remove(boards, name)
	snapshot = dict(b.disk.blocks)
	for index in range(4, -1, -1):
		b.inputs.append((service.PREVIOUS, ROOT, index, max(0, keep-index-1)))
	b.inputs.append((service.PREVIOUS, ROOT, 0, keep))
	press(boards, BACK, 2)
	m = b.m
	require(m.read(REVERSE, 1) == 1 and m.read(ROWS, 1) == keep and m.read(STATE, 1) == 2)
	require(not m.read(CURSOR) and not m.read(COUNT) and not m.read(LEVELS+8))
	require(m.read(LEVELS+4) == keep-1)
	require([e[1] for e in m.events if e[0] == "browser-label"] == [j[0] for j in JOBS[:keep]])
	require([m.string(NAMES+200*(4-i)) for i in range(5)] == [j[0] for j in JOBS[:keep]]+[b""]*(5-keep))
	require(not any(b.u.mem_read(TYPES, 5)))
	press(boards, BACK, 2)
	choose(boards, TOP_LEFT, JOBS[0][0])
	selected(boards, JOBS[0])
	require(len(b.scans) == 16 and not m.read(LOCKS) and b.disk.blocks == snapshot)
	b.check()
	return len(b.scans)


def verify(archive, owners):
	source = Path(__file__).with_name("browser_provider.c")
	sections, entries, imports = build.link_test(archive, owners, application=True, provider=source)
	require(not imports and entries.keys() == owners.keys())
	panel = DialogPanel(sections, entries)
	steps = 0
	for clusters, removed in ((1000, False), (5000, False), (90000, False), (5000, True)):
		with ExitStack() as stack:
			boards = boot(stack, systems_for(sections, entries, None, None), panel,
				Volume(clusters, 1, 2048), LinkedBrowser)
			steps += exercise(boards, removed)
	for keep in (1, 3, 4):
		with ExitStack() as stack:
			boards = boot(stack, systems_for(sections, entries, None, None), panel,
				Volume(5000, 1, 2048), LinkedBrowser)
			steps += shortened(boards, keep)
	return steps
