"""Observe the first unlink on a confirmed Stop and call FAT separately at the poll."""
from collections import Counter
from contextlib import ExitStack

from unicorn import arm_const as arm

from display_dispatch_test import FLAGS
from display_leveling import PAGE
from machine import REGS, require
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import call, press, scratch
from sd_board_close_fault import DIRTY, WINDOW
from sd_board_irq import END
from sd_board_job import OPTIONS, OK, ControlPanel
from sd_board_mount import PFT, compare, models
from sd_board_restore import SeekBoard, restored
from sd_files import FILE, link
from sd_position import ACTIVE, RECORD
from sd_provider_restore_fault import example
from sd_reopen import STATUS

NAME = 0x20001ce0
SECTOR = VOLUME+0x30
# Fault 0 is the first directory read. Fault 1 is its write. Faults
# 2 through 5 exercise the two FAT copies and the FAT32 info sector.
CASES = ((None, None), (0, "retry"), (1, "sync"), (0, "repeat"), (1, "repeat"),
	(1, "name"), (2, None), (3, None), (4, None), (5, None))


class ObserveStop:
	def connect(self, *args):
		self.faults = []
		self.paths = []
		self.first_return = []
		super().connect(*args)
		self.at(self.entries["q5_fat_unlink"], self.unlink)

	def unlink(self, u, pc, width, user):
		self.paths.append(self.m.string(u.reg_read(REGS[0])))
		if len(self.paths) == 1:
			self.at(u.reg_read(arm.UC_ARM_REG_LR) & ~1, self.returned)

	def returned(self, u, pc, width, user):
		# Observe the unmodified result before any caller action.
		if not self.first_return:
			m = self.m
			self.first_return.append((u.reg_read(REGS[0]), m.read(DIRTY, 2), m.read(SECTOR),
				m.read(WINDOW+32, 1), len(self.disk.transfers)))

	def inject_at(self, offset):
		self.faults.append(len(self.served)+offset)

	def schedule(self, u, pc, width, user):
		if self.pending and len(self.served) in self.faults:
			self.fault, self.failure = 2, len(self.served)
		super().schedule(u, pc, width, user)

	def check(self):
		if not self.faults:
			return super().check()
		require(not self.pending and not self.suspended and not self.u.reg_read(arm.UC_ARM_REG_PRIMASK))
		require(self.served == [2 if i in self.faults else END for i in range(len(self.served))])
		require(len(self.served)+len(self.masked) == len(self.disk.transfers))
		require(sum(t[-1] for t in self.disk.transfers) == self.served.count(2))
		if not self.original:
			require(self.visits["q5_sdio_irq"] == len(self.served))


class UnlinkBoard(ObserveStop, SeekBoard):
	pass


def steps(v):
	return [(False, v.root), (True, v.root), (False, v.first), (True, v.first),
		(True, v.first+v.width), (True, v.base+1)]


def initial(b, index, start):
	v = b.volume
	ops = steps(v)
	if index in (0, 1, 2, 3):
		ops = ops[:index+1]
	expected = [(write, n, 1, i == index) for i, (write, n) in enumerate(ops)]
	require(b.disk.transfers[start:start+len(expected)] == expected)
	# Root and primary FAT errors propagate. Mirror and FSInfo errors do not.
	results = ((1, 0, v.first, 255), (1, 1, v.root, 0xe5), (1, 0, v.root, 0xe5),
		(1, 0x101, v.first, 255))
	value = results[index] if index in (0, 1, 2, 3) else (0, 0, 0, 0)
	require(b.first_return == [(*value, start+len(expected))], b.first_return, value)
	return start+len(expected)


def retained(b, disk, survives, freed, mirror):
	v = b.volume
	expected = bytearray(disk[v.root])
	if not survives:
		expected[32] = 0xe5
	require(b.disk.blocks[v.root] == bytes(expected))
	released = bytearray(disk[v.first])
	link(released, v.fat, 4, 0)
	for copy, clear in enumerate((freed, mirror)):
		sector = v.first+copy*v.width
		require(b.disk.blocks[sector] == (bytes(released) if clear else disk[sector]))
	# Also protect the job, the recovery data and every unrelated sector.
	for sector in disk.keys() | b.disk.blocks.keys():
		if sector not in (v.root, v.first, v.first+v.width, v.base+1):
			require(b.disk.blocks.get(sector) == disk.get(sector))


def confirm(boards, index):
	press(boards, OPTIONS, 21)
	start = len(boards[0].disk.transfers)
	for b in boards:
		require(not b.paths and b.m.string(NAME) == PFT)
		if index is not None:
			b.inject_at(index)
	press(boards, OK, 1)
	for b in boards:
		m = b.m
		initial(b, index, start)
		require(m.read(PAGE, 1) == 1 and m.read(STATUS, 1) == 4 and m.read(FLAGS, 1) == 4 and not m.read(FILE+ACTIVE, 1))
		require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.read(RECORD, 1) == b.eeprom[0x44c] == 0xa8)
	return start


def follow(boards, start, index, action):
	b = boards[0]
	m, v = b.m, b.volume
	mark = initial(b, index, start)
	for b in boards:
		require(b.paths == [PFT] and len(b.disk.transfers) == mark)
	# These explicit calls run at a parked foreground poll. The mapped
	# dialog has returned. No response is supplied for the poll itself.
	extra = []
	if action:
		repeated = action == "repeat"
		if repeated:
			for b in boards:
				b.inject_at(0)
		with scratch(boards):
			if action == "name":
				call(boards, 4, "fat_unlink", NAME)
			elif index == 0:
				call(boards, int(repeated), "fat_unlink", NAME)
				extra = [(w, n, 1, repeated) for w, n in steps(v)[:1 if repeated else 6]]
			else:
				call(boards, int(repeated), "fat_sync", VOLUME)
				extra = [(True, v.root, 1, repeated)]
	for b in boards:
		require(b.paths == [PFT]*(2 if action == "name" or index == 0 else 1))
		require(b.disk.transfers[mark:] == extra)
		require(b.served.count(2) == len(b.faults) and not b.uart[-1])
		require(b.m.read(FLAGS, 1) == 4 and b.m.read(FILE) == b.m.read(LOCKS) == VOLUME)
		b.check()
	if index == 1:
		require(m.read(SECTOR) == v.root and m.read(WINDOW+32, 1) == 0xe5)
		require(m.read(DIRTY, 1) == int(action != "sync"))


def exercise(stack, systems, panel, index, action):
	v, image, disk = example()
	boards = []
	for code, entries, raw in systems:
		b = UnlinkBoard(code, entries, bytearray(image), True, raw)
		b.connect(stack, panel, v, dict(disk), True)
		b.start(0x55)
		b.check()
		boards.append(b)
	compare(boards, "retained card with mounted input")
	restored(boards, True)
	before = boards[-1].visits["q5_dispatch_command"]
	start = confirm(boards, index)
	follow(boards, start, index, action)
	require(boards[-1].visits["q5_dispatch_command"] == before)
	survives = action in ("name", "repeat")
	freed = index in (None, 4, 5) or action == "retry"
	for b in boards:
		retained(b, disk, survives, freed, freed and index != 4)
		if index == 5:
			require(b.disk.blocks[v.base+1] == disk[v.base+1])
	return dict(boots=1, confirmed=1, errors=len(b.faults), followups=int(bool(action)),
		survived=int(survives), different_fats=int(index == 4), sdio=len(b.served))


def verify(sections, entries, raw=None, offsets=None):
	panel = ControlPanel(sections, entries)
	systems = list(models(sections, entries, raw, offsets))
	total = Counter()
	for index, action in CASES:
		with ExitStack() as stack:
			total.update(exercise(stack, systems, panel, index, action))
	return dict(total)
