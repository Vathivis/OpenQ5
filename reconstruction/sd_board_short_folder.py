"""Follow the folder flag and selected child after a short reverse scan."""
from collections import Counter
from contextlib import ExitStack
from struct import pack

from machine import require
from sd_blocks import LOCKS
from sd_board_browser import ROOT, boot, directory, paint, press, scratch, selected, systems_for
from sd_board_contract import ContractBoard, create, page
from sd_board_filter import BACK, FORWARD, HOME
from sd_board_mount import Volume
from sd_board_reverse import FIRST, JOBS, remove
from sd_board_select import DialogPanel, choose, confirm
from sd_browser_page import NAMES, REVERSE, ROWS, STATE, TYPES
from sd_browser_start import BASE, COUNT, CURSOR, DEPTH, LEVELS, PATH
from sd_open import CFG, SAMPLE
import storage_replies as service

FOLDER = b"1:/BOX.GCO"
CHILD = (FOLDER+b"/CHILD.GCO", b"M106 S61\n")
ENTRIES = [(FOLDER, None), *JOBS[1:]]
CASES = ((1000, 1, True), (5000, 2, False), (90000, 3, True), (5000, 4, False))


class Reduced(ContractBoard):
	def supply(self, site):
		if site != service.PREVIOUS:
			return super().supply(site)
		# Supply a short page in high slots as in the paired reverse
		# layout check. The real caller owns both cursor and level.
		wanted, folder, cursor, count, entry = self.inputs.popleft()
		m = self.m
		require((site, m.string(PATH), m.read(CURSOR), m.read(ROWS, 1)) == (wanted, folder, cursor, count))
		require(not m.read(REVERSE, 1) and m.read(LEVELS+8) == 1)
		if entry is False:
			m.write(STATE, 0, 1)
		elif entry is None:
			require(not cursor and count == self.keep)
			m.write(NAMES, bytes((5-count)*200))
			m.write(TYPES, bytes(5-count))
			m.write(STATE, 2, 1)
			m.write(COUNT, 0)
		else:
			path, content = entry
			slot = count+5-self.keep
			m.write(NAMES+200*slot, path+b"\0")
			m.write(TYPES+slot, int(content is None), 1)
			m.write(ROWS, count+1, 1)
			m.write(STATE, 1, 1)
			if not cursor:
				m.write(COUNT, 1)
		self.scans.append((site, folder, cursor, count, entry and entry[0]))


def select_child(boards, keep, skip):
	with scratch(boards):
		if not skip:
			remove(boards, CFG)
		for path, data in (*ENTRIES, CHILD):
			create(boards, path, data)
	root = [(CFG, SAMPLE)] if skip else []
	require(directory(boards, ROOT, root+ENTRIES) == root+ENTRIES)
	rows = [False]*int(skip)+ENTRIES
	start = int(skip)
	page(boards, HOME, service.PAGE, ROOT, rows, range(start+5), range(start, start+5),
		(start, start+4, 0), start+5)
	page(boards, FORWARD, service.NEXT, ROOT, rows, range(start+5, start+10), range(start+5, start+10),
		(start+5, start+9, 1), start+10)
	with scratch(boards):
		for path, _ in ENTRIES[keep:]:
			remove(boards, path)
	current = ENTRIES[:keep]
	require(directory(boards, ROOT, root+current) == root+current)
	snapshot = dict(boards[0].disk.blocks)
	for b in boards:
		b.keep = keep
		count = 0
		for i in range(start+4, start-1, -1):
			item = current[i-start] if i-start < keep else False
			b.inputs.append((service.PREVIOUS, ROOT, i, count, item))
			count += int(bool(item))
		# With a skipped file at zero, END goes straight to the caller.
		# With a hit at zero, it arrives on a second call at that index.
		b.inputs.append((service.PREVIOUS, ROOT, 0, count, None))
	press(boards, BACK, 2)
	for b in boards:
		m = b.m
		require(m.read(REVERSE, 1) == 1 and m.read(ROWS, 1) == keep and m.read(STATE, 1) == 2)
		require(not m.read(CURSOR) and not m.read(COUNT) and not m.read(DEPTH, 1))
		require(m.cpu.mem_read(LEVELS, 12) == pack("<III", start+5, start+keep-1, 0))
		require([m.string(NAMES+200*(4-i)) for i in range(5)] == [x[0] for x in current]+[b""]*(5-keep))
		require(m.cpu.mem_read(TYPES, 5) == bytes(4)+b"\1")
		require([e[1] for e in m.events if e[0] == "browser-label"] == [x[0] for x in current])
		require(all(m.read(BASE+24*i, 2) for i in range(keep)))
		b.prior = 0
	paint(boards, FIRST, service.PAGE, FOLDER, 0, [CHILD], 0)
	for b in boards:
		m = b.m
		require(m.read(DEPTH, 1) == 1 and m.string(PATH) == FOLDER and m.string(NAMES) == CHILD[0])
		require(len(b.scans) == start+18 and not m.read(LOCKS) and b.disk.blocks == snapshot)
	choose(boards, FIRST, CHILD[0])
	selected(boards, CHILD)
	return snapshot


def verify(sections, entries, raw=None, offsets=None):
	total = Counter()
	panel = DialogPanel(sections, entries)
	for k, keep, skip in CASES:
		with ExitStack() as stack:
			boards = boot(stack, systems_for(sections, entries, raw, offsets), panel,
				Volume(k, 1, 2048), Reduced)
			snapshot = select_child(boards, keep, skip)
			confirm(boards, CHILD[0], int(not skip))
			for b in boards:
				require(b.disk.blocks == snapshot and not b.m.read(LOCKS))
				b.check()
			b = boards[0]
			total.update(boots=1, scans=len(b.scans), previous=6, rows=keep,
				dialog_calls=len(b.dialogs), sdio=len(b.served))
	return dict(total)
