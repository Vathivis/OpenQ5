"""Queue real UI actions before the receiver's external poll on a failed reopen."""
from collections import Counter, deque
from itertools import product

from display_confirm import ACTIONS
from display_dispatch_test import FLAGS
from machine import FLASH, REGS, require
from receiver import COMMENT, LENGTH
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import call, scratch
from sd_board_capture_replay import ReplayBoard, command, open_job
from sd_board_complete import foreground
from sd_board_job import CURSOR, HISTORY, LENGTH as SIZE
from sd_board_mount import compare, models
from sd_board_multi import mount
from sd_board_resume import FAN, JOB
from sd_board_swap import card
from sd_command_service import SELECTED, resume
from sd_files import FILE, POSITION
from sd_position import ACTIVE, OFFSET, RECORD
from sd_reopen import STATUS
from sd_scan import DEBUG, HEAD, PENDING
from storage_replies import RETRY, SITES, request

PREFIX = b"M106 S45\n;".ljust(506, b".")+b"\n"
OLD = PREFIX+b"M106 S17\n     M114\n"
NEW = PREFIX+b"     M106 S73\nM114\n"
COMMENTED = OLD[:506]+b"x"*6+OLD[512:]


class QueuedBoard(ReplayBoard):
	def attach(self, *args):
		super().attach(*args)
		self.cards = deque()
		self.replies_to_poll = deque()
		self.retries = []
		self.actions = []
		self.seeks = []
		self.at(self.entries["q5_file_seek"], self.seeking)
		self.at(self.entries["q5_ui_action"], self.action)
		if self.original:
			self.at(FLASH+SITES[RETRY], self.stop, RETRY)

	def seeking(self, u, pc, width, unused):
		self.seeks.append((u.reg_read(REGS[0]), u.reg_read(REGS[1])))

	def action(self, u, pc, width, unused):
		# Stock R2 is the next queue index. The reconstructed poll exposes
		# the inherited R4 as the third C argument (display_print.h).
		inherited = u.reg_read(REGS[4 if self.original else 2])
		self.actions.append((u.reg_read(REGS[0]), u.reg_read(REGS[1]), inherited))

	def identify(self, u, pc, width, unused):
		if len(self.starts) >= 2 and not len(self.starts) % 2:
			require(self.cards, "unexpected retry")
			next_card = self.cards.popleft()
			require(next_card.total == self.disk.capacity and next_card.root == self.volume.root)
			self.disk.blocks = dict(next_card.blocks)
		super().identify(u, pc, width, unused)

	def stop(self, u, pc, width, stage):
		site = stage if self.original else u.reg_read(REGS[0])
		if site != RETRY:
			return super().stop(u, pc, width, stage)
		m = self.m
		require(request(m, self.original, stage) == RETRY)
		require(self.replies_to_poll and not m.read(PENDING, 1))
		self.retries.append((m.read(FLAGS, 1), m.read(FILE), m.read(LOCKS), m.read(POSITION),
			m.read(FILE+OFFSET), m.read(LENGTH, 1), m.read(COMMENT, 1), m.read(FILE+ACTIVE, 1)))
		m.write(FILE+ACTIVE, self.replies_to_poll.popleft(), 1)
		resume(m, pc, self.original)


def start(systems, volume):
	boards = mount(systems, volume, 2, False, cls=QueuedBoard)
	for b in boards:
		b.m.write(DEBUG, 1, 1)
	m = open_job(boards, command(boards, 32), 1)
	require(m.read(FILE+12) == len(OLD))
	for b in boards:
		b.m.write(SELECTED, JOB+b"\0")
		b.m.write(SIZE, len(OLD))
		b.m.write(FILE+OFFSET, 0)
		b.m.write(CURSOR, HISTORY)
		b.m.write(FILE+ACTIVE, 1, 1)
		b.m.write(STATUS, 1, 1)
		b.m.write(DEBUG, 6, 1)
	compare(boards, "explicit active input")
	foreground(boards, "first line")
	require(m.read(POSITION) == m.read(FILE+OFFSET) == 9 and m.read(FAN, 1) == 45)
	return boards


def enqueue(boards, action):
	with scratch(boards):
		for b in boards:
			b.m.events.clear()
			b.call("menu_enqueue", (action,))
		compare(boards, action)


def exercise(systems, missing, comment, active, twice):
	volume = card(COMMENTED if comment else OLD)
	boards = start(systems, volume)
	m = boards[0].m
	actions = [1014, 1108] if twice else [1108]
	for action in actions:
		enqueue(boards, action)
	require(m.read(ACTIONS+40, 2) == len(actions) << 8 and not m.read(FLAGS, 1))
	bad = card(None if missing else b"")
	cards = [bad]*len(actions)
	if active:
		cards.append(card(NEW, 8))
	for b in boards:
		b.cards.extend(cards)
		b.replies_to_poll.extend([1]*int(twice)+[active])
		b.failure = len(b.served)
		b.fault = 2
	initial = bytes(boards[0].eeprom)
	foreground(boards, "CRC on the next link")
	# The queue is consumed by q5_poll_ui_event inside the failed read.
	# Each request sees the bits posted up to this point in the same pass.
	flags = [1, 5] if twice else [4]
	buffered = 0 if comment else 5
	handle = 0 if missing else VOLUME
	position = 512 if missing else 0
	kept = buffered if missing else 0
	seeks = [] if missing else [(FILE, 512-buffered)]+[(FILE, 512)]*int(twice)
	if active:
		seeks.append((FILE, 512-kept))
	for b in boards:
		m = b.m
		b.check()
		require(not b.cards and not b.replies_to_poll and b.disk.blocks == cards[-1].blocks)
		require(b.served[b.failure] == 2 and b.disk.transfers[b.failure] == (False, volume.first, 1, True))
		require(b.actions == [(0x2000bea0, action, HEAD) for action in actions])
		require(b.retries == [(flag, handle, handle, position, 512, kept, int(comment), 1) for flag in flags])
		require(b.seeks == seeks and b.opens[-len(cards):] == [(JOB, 1)]*len(cards))
		require(m.read(ACTIONS+40, 2) == 0x101*len(actions) and m.read(FLAGS, 1) == flags[-1])
		require(not m.read(LENGTH, 2) and not m.read(PENDING, 1) and m.read(FILE+ACTIVE, 1) == (active == 1))
		require(m.read(RECORD, 1) == initial[0x44c] and b.eeprom == initial and m.read(STATUS, 1) == 1)
		require(len(b.played) == 1+bool(active))
		if not active:
			require(m.read(FILE) == m.read(LOCKS) == handle and m.read(POSITION) == position)
			require(m.read(FILE+OFFSET) == 512 and m.read(FAN, 1) == 45 and not b.uart[-1])
		elif comment:
			# The comment bit survived the change of medium. It hides the
			# first line on the new sector until the receiver meets its LF.
			require(m.read(POSITION) == m.read(FILE+OFFSET) == 526)
			require(b.played[-1][0] == b"M114" and m.read(FAN, 1) == 45 and b"X:0.00" in b.uart[-1])
		else:
			require(m.read(POSITION) == 521 and m.read(FILE+OFFSET) == 521+kept)
			require(b.played[-1][0] == b" "*kept+b"M106 S73" and m.read(FAN, 1) == 73)
			require(b.uart[-1] == b"Fanspeed:73\r\n")
	# The caller itself does not release the reader on a zero reply.
	with scratch(boards):
		m = call(boards, 0 if active or not missing else 9, "file_close", FILE)
		require(not m.read(FILE) and not m.read(LOCKS))
	require(boards[-1].requests == [(32, JOB[3:])])
	return dict(resets=1, commands=1, actions=len(actions), replies=len(flags), cancelled=int(not active),
		dispatched=len(boards[0].played), sdio=len(boards[0].served), seeks=len(seeks))


def verify(sections, entries, raw=None, offsets=None):
	total = Counter()
	systems = list(models(sections, entries, raw, offsets))
	for args in product((False, True), (False, True), (0, 1, 2), (False, True)):
		total.update(exercise(systems, *args))
	return dict(total)
