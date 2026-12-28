"""Change the simulated card between re-identifications during a live read retry."""
from collections import deque
from contextlib import ExitStack

from display_leveling import PAGE
from display_print_test import PRINT
from machine import require
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import ROOT, boot, call, directory, paint, scratch
from sd_board_complete import foreground
from sd_board_mount import Volume, compare, models
from sd_board_resume import DONE, FAN, JOB
from sd_board_select import DialogBoard, DialogPanel, choose, confirm
from sd_browser_event import SELECTED
from sd_files import FILE, POSITION, link
from sd_names import short_entry
from sd_open import CFG, SAMPLE
from sd_position import ACTIVE, OFFSET, RECORD
from sd_scan import HEAD, PENDING
import storage_replies as service

ORIGINAL = b"M106 S17\nM114\n"
REPLACED = b"M106 S73\nM114\n"
LENGTH = FILE+0x45c


def card(content, cluster=5, clusters=5000):
	vol = Volume(clusters, 1, 2048)
	if content is None:
		return vol
	root = bytearray(vol.blocks[vol.root])
	root[32:64] = short_entry(b"PRINT   GCO", cluster if content else 0, len(content))
	vol.blocks[vol.root] = bytes(root)
	if content:
		fat = bytearray(vol.blocks[vol.first])
		for i in range(0, len(content), 512):
			n = cluster+i//512
			link(fat, vol.fat, n, n+1 if i+512 < len(content) else 0xfffffff)
			vol.blocks[vol.data+n-2] = content[i:i+512].ljust(512, b"\0")
		vol.blocks[vol.first] = vol.blocks[vol.first+vol.width] = bytes(fat)
	return vol


class SwapBoard(DialogBoard):
	sites = (*DialogBoard.sites, service.RETRY)

	def connect(self, *args):
		super().connect(*args)
		self.cards = deque()
		self.swaps = []
		self.answers = deque()
		self.retries = []

	def identify(self, u, pc, width, user):
		# Each attempt initializes the card, then mounting initializes it again.
		if len(self.starts) >= 2 and not len(self.starts) % 2:
			require(self.cards, "Unexpected card initialization", self.starts)
			card = self.cards.popleft()
			require(card.total == self.disk.capacity and card.root == self.volume.root)
			self.disk.blocks = dict(card.blocks)
			self.swaps.append(len(self.disk.transfers))
		super().identify(u, pc, width, user)

	def supply(self, site):
		if site != service.RETRY:
			return super().supply(site)
		m = self.m
		require(self.answers and m.read(FILE+ACTIVE, 1) == 1 and not m.read(PENDING, 1))
		require(m.string(SELECTED) == JOB and m.read(PAGE, 1) == 3)
		self.retries.append((m.read(FILE), m.read(LOCKS), m.read(POSITION), m.read(FILE+OFFSET),
			m.read(HEAD+2, 1), m.read(LENGTH)))
		if not self.answers.popleft():
			m.write(FILE+ACTIVE, 0, 1)


def begin(stack, systems, panel, vol, content):
	boards = boot(stack, systems, panel, vol, SwapBoard)
	items = directory(boards, ROOT, [(CFG, SAMPLE), (JOB, content)])
	paint(boards, (270, 125), service.PAGE, ROOT, 0, items, 0)
	choose(boards, (103, 70), JOB)
	confirm(boards, JOB, 1)
	with scratch(boards):
		m = call(boards, 0, "file_open", FILE, SELECTED, 1)
		require(m.read(FILE+12) == len(content) and m.read(LOCKS) == VOLUME)
	for b in boards:
		require(not b.m.read(FILE+ACTIVE, 1) and not b.m.read(FILE+OFFSET))
		require(not b.m.read(LENGTH) and not b.m.read(POSITION))
		# Explicit poll input as in 81, with the size of the file just opened.
		b.m.write(LENGTH, b.m.read(FILE+12))
		b.m.write(FILE+ACTIVE, 1, 1)
	compare(boards, "file input enabled")
	return boards


def fault(boards, cards, answers):
	for b in boards:
		b.failure = len(b.served)
		b.fault = 2
		b.cards.extend(cards)
		b.answers.extend(answers)
	return len(boards[0].served)


def check_attempts(boards, start, cards, reads):
	for b in boards:
		b.check()
		require(not b.cards and not b.answers and not b.masked)
		require(b.starts == [0, 0]+[v for x in b.swaps for v in (x, x)])
		require(b.disk.blocks == cards[-1].blocks and b.opens[-len(cards):] == [(JOB, 1)]*len(cards))
		require(b.disk.transfers[start:] == reads, b.disk.transfers[start:], reads)
		require(b.served[start] == 2 and not b.m.read(PENDING, 1))
		require(b.m.read(PRINT+5, 1) == 1 and b.m.read(PAGE, 1) == 3)
		require(b.retries == boards[0].retries)


def verify(sections, entries, raw=None, offsets=None):
	vol = card(ORIGINAL)
	panel = DialogPanel(sections, entries)
	cards = [card(None), card(b""), card(REPLACED, 8)]
	with ExitStack() as stack:
		boards = begin(stack, models(sections, entries, raw, offsets), panel, vol, ORIGINAL)
		start = fault(boards, cards, [True, True])
		count = boards[-1].visits["q5_dispatch_command"]
		foreground(boards, "failed sector, missing job, empty job, replacement")
		reads = [(False, vol.data+3, 1, True)]
		for replacement in cards:
			reads.extend((False, n, 1, False) for n in replacement.mount_reads())
		reads.append((False, vol.data+6, 1, False))
		check_attempts(boards, start, cards, reads)
		for b in boards:
			m = b.m
			require(b.retries == [(0, 0, 0, 0, 0, len(ORIGINAL)),
				(VOLUME, VOLUME, 0, 0, 0, len(ORIGINAL))], b.retries)
			require(m.read(FILE+16) == 8 and m.read(POSITION) == m.read(FILE+OFFSET) == 9)
			require(m.read(FILE+ACTIVE, 1) == 1 and m.read(FAN, 1) == 73)
			require(b.uart[-1] == b"Fanspeed:73\r\n", b.uart[-1])
		foreground(boards, b"M114 from replacement")
		for b in boards:
			require(b.m.read(POSITION) == b.m.read(FILE+OFFSET) == len(REPLACED))
			require(b"X:0.00 Y:0.00 Z:0.000" in b.uart[-1])
		foreground(boards, b"EOF from replacement")
		for b in boards:
			require(b.uart[-1] == DONE and not b.m.read(FILE+ACTIVE, 1))
			require(b.m.read(RECORD, 1) == b.eeprom[0x44c] == 0xa9 and b.m.read(LOCKS) == VOLUME)
			require(b.disk.blocks == cards[-1].blocks)
			b.check()
		require(boards[-1].visits["q5_dispatch_command"] == count+2)
		board = boards[0]
		return dict(resets=1, serial=2, touches=3, swaps=len(board.swaps), retries=len(board.retries),
			dispatched=2, sdio=len(board.served), eeprom=board.chip.access.total())
