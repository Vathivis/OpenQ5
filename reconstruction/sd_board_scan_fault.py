"""Compare the active buttons after an end reply at four directory positions."""
from collections import Counter
from contextlib import ExitStack
from struct import pack

from machine import require
from sd_blocks import LOCKS
from sd_board_browser import (DIR, INFO, LONG, ROOT, SOURCE, boot, call, directory, media,
	paint, press, scratch, selected, systems_for)
from sd_board_contract import ContractBoard, page
from sd_board_filter import BACK, FORWARD, HOME
from sd_board_reverse import FIRST
from sd_board_select import CANCEL, DialogPanel, choose
from sd_board_stale import broken_link, page_state
from sd_browser_event import SELECTED
from sd_browser_media import BOX, MODELS, models
from sd_browser_page import NAMES, REVERSE, ROWS, STATE, TYPES
from sd_browser_start import BASE, COUNT, CURSOR, DEPTH, LEVELS, PATH
from sd_open import CFG, SAMPLE
import storage_replies as service

SECOND = (104, 70)
CASES = ((90000, service.NEXT, 5), (1000, service.NEXT, 7),
	(5000, service.PREVIOUS, 4), (90000, service.PREVIOUS, 2))


def start(boards, point):
	page(boards, point, service.PAGE, ROOT, [False, (MODELS, None)], range(3), (1,), (1, 0, 0), 3)
	for b in boards:
		b.prior = 0
	paint(boards, FIRST, service.PAGE, MODELS, 0, models()[:5], 0)


class Navigation(ContractBoard):
	def supply(self, site):
		if site != service.PREVIOUS or not self.partial:
			return super().supply(site)
		# Supply a short result in the two slots the reverse caller draws.
		wanted, folder, cursor, count, entry = self.inputs.popleft()
		m = self.m
		require((site, m.string(PATH), m.read(CURSOR), m.read(ROWS, 1)) == (wanted, folder, cursor, count))
		require(not m.read(COUNT) and not m.read(REVERSE, 1))
		if entry is None:
			require(count == 2 and cursor == 2)
			m.write(NAMES, bytes(600))
			m.write(TYPES, bytes(3))
			m.write(STATE, 2, 1)
		else:
			path, content = entry
			m.write(NAMES+200*(3+count), path+b"\0")
			m.write(TYPES+3+count, int(content is None), 1)
			m.write(ROWS, count+1, 1)
			m.write(STATE, 1, 1)
		self.scans.append((site, folder, cursor, count, entry and entry[0]))


def read_error(boards, index, rows):
	# A separate FAT call establishes the I/O result. The response at
	# the missing scan call remains an explicit input on both machines.
	if index == 5:
		broken_link(boards, rows)
		return
	with scratch(boards):
		for b in boards:
			b.m.write(SOURCE, MODELS+b"\0")
			b.m.write(INFO, b"\xcd"*24+pack("<II", LONG, 512))
		m = call(boards, 0, "directory_open", DIR, SOURCE)
		sector = m.read(DIR+16)
		for b in boards:
			b.fault, b.failure = 2, len(b.served)
		call(boards, 1, "directory_read", DIR, INFO)
		require(not m.read(DIR+16) and m.read(INFO) == 0xcdcdcdcd)
		for b in boards:
			require(b.disk.transfers[-1] == (False, sector, 1, True))


def failed_page(boards, site, index, rows, linked):
	reverse = site == service.PREVIOUS
	point = BACK if reverse else FORWARD
	count = 4-index if reverse else index-5
	prior = page_state(boards[0].m)
	old = boards[0].m.string(SELECTED)
	visible = rows[3:5] if reverse else rows[5:7]
	for b in boards:
		b.partial = bool(count)
		b.prior = b.m.read(STATE, 1)
		for n in range(count+1):
			cursor = 4-n if reverse else 5+n
			b.inputs.append((site, MODELS, cursor, n, rows[cursor] if n < count else None))
	press(boards, point, 2)
	for b in boards:
		m = b.m
		require(b.served.count(2) == 1 and not m.read(LOCKS) and not m.read(COUNT))
		require(m.read(CURSOR) == (index-1 if reverse else index+1) and m.read(ROWS, 1) == count)
		require(m.read(STATE, 1) == 2 and m.read(REVERSE, 1) == bool(count and reverse))
		require(m.read(DEPTH, 1) == 1 and m.string(PATH) == MODELS)
		labels = [e[1] for e in m.events if e[0] == "browser-label"]
		if count:
			level = (5, 4, 0) if reverse else (5, 0, 1)
			require(labels == [item[0] for item in visible])
			for i, (path, data) in enumerate(visible):
				slot = 4-i if reverse else i
				require(m.read(BASE+24*i, 2) and m.string(NAMES+200*slot) == path)
				require(m.read(TYPES+slot, 1) == (data is None))
			if reverse:
				require(b.u.mem_read(NAMES, 600) == bytes(600))
			elif linked:
				# The OpenQ5 scanner retires stale paths and folder bits on a short redraw.
				unused = 5-count
				require(b.u.mem_read(NAMES+200*count, 200*unused) == bytes(200*unused))
				require(b.u.mem_read(TYPES+count, unused) == bytes(unused))
			else:
				require(m.string(NAMES+400) == rows[2][0])
		else:
			level = (5, 9, 1) if reverse else (0, 0, 0)
			require(not labels and prior == page_state(m))
		require(b.u.mem_read(LEVELS+12, 12) == pack("<III", *level))
		b.partial = False
		b.prior = 2
	if index == 4:
		# Previous still has a nonzero page. The next press retries it.
		paint(boards, BACK, service.PREVIOUS, MODELS, 4, rows[:5], 0)
	else:
		before = len(boards[0].scans)
		if count:
			# The third position has no button after the short redraw.
			press(boards, (188, 66), 2)
		press(boards, point, 2)
		require(len(boards[0].scans) == before)
		for b in boards:
			require(b.m.string(SELECTED) == old and not b.dialogs)
	return visible[1] if count else rows[1]


def navigate(boards, site, index, linked):
	snapshot = dict(boards[0].disk.blocks)
	require(directory(boards, ROOT, [(CFG, SAMPLE), (MODELS, None)]) == [(CFG, SAMPLE), (MODELS, None)])
	rows = directory(boards, MODELS, models())
	start(boards, HOME)
	if site == service.PREVIOUS:
		paint(boards, FORWARD, service.NEXT, MODELS, 5, rows[5:10], 1)
	if linked:
		boards[0].target = (site, index)
	else:
		read_error(boards, index, rows)
	item = failed_page(boards, site, index, rows, linked)
	choose(boards, SECOND, item[0])
	selected(boards, item)
	start(boards, CANCEL)
	paint(boards, FORWARD, service.NEXT, MODELS, 5, rows[5:10], 1)
	for b in boards:
		require(b.m.string(NAMES) == BOX and b.m.string(SELECTED) == item[0])
		require(not b.dialogs and not b.m.read(LOCKS) and b.disk.blocks == snapshot)
		b.check()
	b = boards[0]
	return dict(boots=1, scans=len(b.scans), faults=b.served.count(2), short_pages=int(index in (2, 7)),
		selections=1, probes=b.probes, sdio=len(b.served))


def verify(sections, entries, raw=None, offsets=None):
	panel = DialogPanel(sections, entries)
	total = Counter()
	for k, site, index in CASES:
		volume = media(sections, entries, k)
		with ExitStack() as stack:
			boards = boot(stack, systems_for(sections, entries, raw, offsets), panel, volume, Navigation)
			total.update(navigate(boards, site, index, False))
	return dict(total)
