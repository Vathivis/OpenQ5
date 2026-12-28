"""Compare first, next and previous pages with an explicit one-record filter."""
from collections import Counter
from contextlib import ExitStack

from machine import require
from sd_blocks import LOCKS
from sd_board_browser import ROOT, WRAPPED, boot, directory, scratch, selected, systems_for
from sd_board_contract import ContractBoard, create, page
from sd_board_mount import Volume
from sd_board_select import DialogPanel, choose, confirm
from sd_browser_event import SELECTED
from sd_open import CFG, SAMPLE
import storage_replies as service

HOME = (270, 125)
FORWARD = (185, 162)
BACK = (103, 162)
FIFTH = (22, 162)
VISIBLE = (2, 4, 5, 7, 9)
LONG = b"1:/A long print ".ljust(92, b"x")+b".gcode"
TOO_LONG = b"1:/A long print ".ljust(93, b"y")+b".gcode"
DATA = b"M106 S98\n"
ITEMS = [(CFG, SAMPLE), (b"1:/NO.GC", b"a"), (b"1:/ONE.G", b"M114\n"),
	(b"1:/NO.GCOD", b"b"), (b"1:/BOX.BIN", None), (b"1:/Two.GcO", b"M114\n"),
	(b"1:/JOB.GCO.TXT", b"c"), (b"1:/Mixed.gCoDe", b"M114\n"),
	(TOO_LONG, b"M106 S99\n"), (LONG, DATA), (b"1:/END.GCO", b"M114\n")]


def populate(boards):
	require(len(LONG) == 98 and len(TOO_LONG) == 99)
	with scratch(boards):
		for path, data in ITEMS[1:]:
			create(boards, path, data)
	items = directory(boards, ROOT, ITEMS)
	return [entry if i in (*VISIBLE, 10) else False for i, entry in enumerate(items)]


def navigate(boards):
	rows = populate(boards)
	snapshot = dict(boards[0].disk.blocks)
	page(boards, HOME, service.PAGE, ROOT, rows, range(10), VISIBLE, (2, 9, 0), 10)
	page(boards, FORWARD, service.NEXT, ROOT, rows, (10, 11), (10,), (10, 0, 1), 12)
	page(boards, BACK, service.PREVIOUS, ROOT, rows, range(9, 1, -1), VISIBLE, (2, 9, 0), 1)
	old = [bytes(b.u.mem_read(WRAPPED+100, 4)) for b in boards]
	choose(boards, FIFTH, LONG)
	for b, guard in zip(boards, old, strict=True):
		require(b.m.string(SELECTED) == LONG)
		require(b.u.mem_read(WRAPPED, 104) == LONG[:32]+b"\n"+LONG[32:]+b"\0"+guard)
		require(b.disk.blocks == snapshot and not b.m.read(LOCKS) and len(b.scans) == 20)
	selected(boards, (LONG, DATA))
	return snapshot


def verify(sections, entries, raw=None, offsets=None):
	total = Counter()
	panel = DialogPanel(sections, entries)
	for clusters, accepted in ((1000, 1), (5000, 0), (90000, 1)):
		with ExitStack() as stack:
			boards = boot(stack, systems_for(sections, entries, raw, offsets), panel,
				Volume(clusters, 1, 2048), ContractBoard)
			snapshot = navigate(boards)
			confirm(boards, LONG, accepted)
			for b in boards:
				require(b.disk.blocks == snapshot and not b.m.read(LOCKS))
				b.check()
			b = boards[0]
			total.update(boots=1, scans=len(b.scans), dialog_calls=len(b.dialogs),
				accepted=accepted, probes=b.probes, sdio=len(b.served))
	return dict(total)
