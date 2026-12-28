"""Run file retry and queued print controls through the linked ARM service."""
from collections import Counter, deque
from itertools import product

from display_confirm import ACTIONS
from display_dispatch_test import FLAGS
from machine import REGS, require
from receiver import COMMENT, LENGTH
from sd_blocks import LOCKS, VOLUME
from sd_board_complete import foreground
from sd_board_job import CURSOR, HISTORY, LENGTH as SIZE
from sd_board_resume import DONE, FAN, JOB
from sd_board_retry_queue import COMMENTED, NEW, OLD, QueuedBoard, enqueue
from sd_board_swap import card
from sd_command_service import SELECTED
from sd_files import FILE, POSITION
from sd_position import ACTIVE, OFFSET, RECORD
from sd_provider_paths import ServiceBoard, link
from sd_reopen import STATUS
from sd_scan import HEAD, PENDING
from storage_replies import RETRY, request


class RetryService(ServiceBoard):
	action = QueuedBoard.action

	def attach(self, *args):
		super().attach(*args)
		self.request = False
		self.cards = deque()
		self.seeks = []
		self.actions = []
		self.retries = []
		self.at(self.entries["q5_file_seek"], self.observe_seek)
		self.at(self.entries["q5_ui_action"], self.action)

	def identify(self, u, pc, width, unused):
		if len(self.starts) >= 2 and not len(self.starts) % 2:
			require(self.cards, "unexpected retry")
			next_card = self.cards.popleft()
			require(next_card.total == self.disk.capacity and next_card.root == self.volume.root)
			self.disk.blocks = dict(next_card.blocks)
		super().identify(u, pc, width, unused)

	def stop(self, u, pc, width, stage):
		if u.reg_read(REGS[0]) != RETRY:
			return super().stop(u, pc, width, stage)
		m = self.m
		require(request(m, False, stage) == RETRY and not m.read(PENDING, 1))
		self.retries.append((m.read(FLAGS, 1), m.read(FILE), m.read(LOCKS), m.read(POSITION),
			m.read(FILE+OFFSET), m.read(LENGTH, 1), m.read(COMMENT, 1), m.read(FILE+ACTIVE, 1)))
		# Continue at the first instruction of openq5_resume.


def start(sections, entries, volume):
	b = RetryService(sections, entries, bytes(2048), False)
	b.attach(volume, 2, volume.blocks, False)
	b.start(0x5c)
	b.send(b"M32 PRINT.GCO\n")
	m = b.m
	require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.read(SIZE) == len(OLD))
	require(m.string(SELECTED) == JOB and m.read(CURSOR) == HISTORY)
	foreground([b], "first line")
	require(m.read(POSITION) == m.read(FILE+OFFSET) == 9 and m.read(FAN, 1) == 45)
	require(m.read(FILE+ACTIVE, 1) == m.read(STATUS, 1) == 1)
	return b


def fault(b, bad, actions):
	for action in actions:
		enqueue([b], action)
	stop = bool(actions and actions[-1] in (1014, 1108))
	require(not b.m.read(FLAGS, 1) and b.m.read(ACTIONS+40, 2) == len(actions) << 8)
	cards = [bad]*max(1, len(actions))
	if not stop:
		cards.append(card(NEW, 8, bad.clusters))
	b.cards.extend(cards)
	b.failure = len(b.served)
	b.fault = 2
	foreground([b], "CRC at the first FAT link")
	b.check()
	require(not b.cards and b.disk.blocks == cards[-1].blocks and b.served[b.failure] == 2)
	require(b.disk.transfers[b.failure] == (False, b.volume.first, 1, True))
	require(b.opens[-len(cards):] == [(JOB, 1)]*len(cards))
	require(b.actions == [(0x2000bea0, a, HEAD) for a in actions])


def exercise(sections, entries, clusters, missing, comment, actions):
	b = start(sections, entries, card(COMMENTED if comment else OLD, clusters=clusters))
	m = b.m
	initial = bytes(b.eeprom)
	bad = card(None if missing else b"", clusters=clusters)
	fault(b, bad, actions)
	keep = 5 if missing and not comment else 0
	handle = 0 if missing else VOLUME
	position = 512 if missing else 0
	flags = [{1108: 4, 1014: 1, 1015: 2}[a] for a in actions] or [0]
	require(b.retries == [(flag, handle, handle, position, 512, keep, int(comment), 1) for flag in flags])
	require(m.string(SELECTED) == JOB and not m.read(FLAGS, 1) and not m.read(PENDING, 1))
	require(not m.read(LENGTH, 2) and m.read(ACTIONS+40, 2) == 0x101*len(actions))
	require(m.read(RECORD, 1) == initial[0x44c] and b.eeprom == initial)
	seeks = [] if missing else [(FILE, 512 if comment else 507)]+[(FILE, 512)]*(len(flags)-1)
	if flags[-1] in (4, 1):
		# Stop releases the reader. Pause leaves an empty reader open.
		paused = flags[-1] == 1
		require(m.read(FILE) == m.read(LOCKS) == (handle if paused else 0))
		require(m.read(STATUS, 1) == (2 if paused else 0) and not m.read(FILE+ACTIVE, 1))
		require(m.read(FILE+OFFSET) == 512 and m.read(POSITION) == position)
		require(m.read(FAN, 1) == 45 and len(b.played) == 1 and not b.uart[-1])
		foreground([b], "no repeated control")
		require(not b.uart[-1] and len(b.played) == 1 and b.eeprom == initial)
	else:
		seeks.append((FILE, 512-keep))
		require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.read(LOCKS+10, 2) == 1)
		require(m.read(STATUS, 1) == m.read(FILE+ACTIVE, 1) == 1 and len(b.played) == 2)
		if comment:
			require(m.read(POSITION) == m.read(FILE+OFFSET) == len(NEW))
			require(b.played[-1][0] == b"M114" and m.read(FAN, 1) == 45)
		else:
			require(m.read(POSITION) == 521 and m.read(FILE+OFFSET) == 521+keep)
			require(b.played[-1][0] == b" "*keep+b"M106 S73" and m.read(FAN, 1) == 73)
			if not keep:
				foreground([b], "M114")
				require(len(b.played) == 3 and b.played[-1][0] == b"M114")
		foreground([b], "logical end")
		require(b.uart[-1] == DONE and not m.read(STATUS, 1) and not m.read(FILE+ACTIVE, 1))
		require(m.read(FILE+OFFSET) == len(NEW) and m.read(POSITION) == len(NEW)-keep)
		require(m.read(RECORD, 1) == b.eeprom[0x44c] == 0xa9)
	require(b.seeks == seeks)
	b.send(b"M22\n")
	require(not m.read(FILE) and not m.read(LOCKS) and not m.read(STATUS, 1))
	b.check()
	return dict(boots=1, actions=len(actions), retry_calls=len(flags), seeks=len(seeks),
		stops=int(flags[-1] == 4), pauses=int(flags[-1] == 1), commands=len(b.played), sdio=len(b.served))


def run(sections, entries):
	total = Counter()
	for case in product((1000, 5000, 90000), (True, False), (False, True), ((), (1014,), (1108,), (1015, 1108))):
		total.update(exercise(sections, entries, *case))
	return dict(total)


def verify(archive, owners):
	return run(*link(archive, owners))
