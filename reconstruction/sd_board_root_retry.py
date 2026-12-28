"""Follow the home-page scan through an empty notice, recovery and selection."""
from collections import Counter
from contextlib import ExitStack
from struct import pack

from machine import require
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import DIR, INFO, LONG, ROOT, SOURCE, boot, call, directory, scratch, selected, systems_for
from sd_board_contract import ContractBoard, create, page
from sd_board_empty import EmptyBoard, empty_touch
from sd_board_filter import HOME
from sd_board_mount import Volume
from sd_board_reverse import FIRST
from sd_board_root import notice_font
from sd_board_select import DialogPanel, choose, confirm
from sd_browser_page import NAMES, ROWS, STATE
from sd_browser_start import COUNT, CURSOR, DEPTH, MENU, PATH
from sd_open import CFG, SAMPLE
import storage_replies as service

ITEM = (b"1:/FOUND.GCO", b"M106 S47\n")
CASES = tuple((k, error) for k in (1000, 5000, 90000) for error in (False, True))


class EmptyCaller(ContractBoard, EmptyBoard):
	pass


def evict(boards):
	with scratch(boards):
		eoc = {1: 0xfff, 2: 0xffff, 3: 0xfffffff}[boards[0].volume.fat]
		call(boards, eoc, "fat_get", VOLUME, 2)


def first(boards, fail, linked):
	require(directory(boards, ROOT, [(CFG, SAMPLE)]) == [(CFG, SAMPLE)])
	if fail:
		with scratch(boards):
			create(boards, *ITEM)
		evict(boards)
	for b in boards:
		b.wrap = fail
		b.prior = 0
		if fail:
			b.fault, b.failure = 2, len(b.served)
		else:
			b.inputs.append((service.PAGE, ROOT, 0, 0, False))
		b.inputs.append((service.PAGE, ROOT, int(not fail), 0, None))
	if fail and not linked:
		# Measure the real I/O failure outside the missing service.
		with scratch(boards):
			for b in boards:
				b.m.write(SOURCE, ROOT+b"\0")
				b.m.write(INFO, b"\xcd"*24+pack("<II", LONG, 512))
			call(boards, 0, "directory_open", DIR, SOURCE)
			m = call(boards, 1, "directory_read", DIR, INFO)
			require(not m.read(DIR+16) and m.read(INFO) == 0xcdcdcdcd)
	snapshot = dict(boards[0].disk.blocks)
	before = boards[-1].visits["q5_dispatch_command"]
	empty_touch(boards, HOME, 1)
	require(boards[-1].visits["q5_dispatch_command"] == before)
	for b in boards:
		m = b.m
		require(m.read(MENU, 1) == 1 and not m.read(MENU+50, 1))
		require(m.string(PATH) == ROOT and not m.read(DEPTH, 1) and m.read(CURSOR) == (1 if fail else 2))
		require(not m.read(ROWS, 1) and m.read(STATE, 1) == 2 and not m.read(COUNT))
		require(b.u.mem_read(NAMES, 1005) == bytes(1005) and not m.read(LOCKS) and b.disk.blocks == snapshot)
		require(not b.dialogs and not b.inputs)
		if fail:
			require(b.disk.transfers[b.failure] == (False, b.volume.root, 1, True) and b.served[b.failure] == 2)
			require(b.samples == [0xfffffc00, 1975, 1976, 1977])
	if not fail:
		with scratch(boards):
			create(boards, *ITEM)
	snapshot = dict(boards[0].disk.blocks)
	page(boards, HOME, service.PAGE, ROOT, [False, ITEM], range(3), (1,), (1, 0, 0), 3)
	choose(boards, FIRST, ITEM[0])
	selected(boards, ITEM)
	return snapshot


def verify(sections, entries, raw=None, offsets=None):
	panel = DialogPanel(sections, entries)
	notice_font(panel)
	total = Counter()
	for k, error in CASES:
		with ExitStack() as stack:
			boards = boot(stack, systems_for(sections, entries, raw, offsets), panel,
				Volume(k, 1, 2048), EmptyCaller)
			snapshot = first(boards, error, False)
			confirm(boards, ITEM[0], int(not error))
			for b in boards:
				require(b.disk.blocks == snapshot and not b.m.read(LOCKS))
				b.check()
			b = boards[0]
			total.update(boots=1, faults=int(error), scans=len(b.scans), waits=3000+int(error),
				dialog_calls=len(b.dialogs), sdio=len(b.served))
	return dict(total)
