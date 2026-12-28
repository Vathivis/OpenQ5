"""Verify the confirmed Stop recovery cleanup from a real accepted dialog."""
from collections import Counter
from contextlib import ExitStack

from display_dispatch_test import FLAGS
from display_leveling import PAGE
from machine import REGS, require
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import press
from sd_board_close_fault import DIRTY
from sd_board_complete import foreground
from sd_board_job import OPTIONS, OK, ControlPanel
from sd_board_mount import PFT
from sd_board_restore import JOB, MOVE, RESTART, SAVED_AT, progress
from sd_board_stop_result import ObserveStop, SECTOR, retained, steps
from sd_files import FILE, link
from sd_position import ACTIVE, RECORD
from sd_provider_restore_fault import Interrupted, boot, example
from sd_reopen import STATUS

ERROR = b"Error:SD recovery cleanup failed\r\n"
# The keys are failed transfer numbers. Each value lists the steps from
# the unbroken 122 trace in the required order, including repeated steps.
ORDER = {
	(): (0, 1, 2, 3, 4, 5),
	(0,): (0, 0, 1, 2, 3, 4, 5),
	(1,): (0, 1, 1, 2, 3, 4, 5),
	(0, 2): (0, 0, 1, 1, 2, 3, 4, 5),
	(0, 1): (0, 0),
	(1, 2): (0, 1, 1),
	(0, 2, 3): (0, 0, 1, 1),
	(2,): (0, 1, 2),
	(3,): (0, 1, 2, 3),
	(4,): (0, 1, 2, 3, 4, 5),
	(5,): (0, 1, 2, 3, 4, 5),
}
SURVIVED = ((0, 1), (1, 2), (0, 2, 3))
PRIMARY = ((2,), (3,))


class Guard(ObserveStop, Interrupted):
	def watch(self):
		self.lookups = []
		self.release = []
		self.at(self.entries["q5_fat_walk"], self.walk)
		self.at(self.entries["q5_fat_get"], self.cluster)

	def walk(self, u, pc, width, user):
		self.lookups.append((self.m.read(u.reg_read(REGS[0])), self.m.string(u.reg_read(REGS[1]))))

	def cluster(self, u, pc, width, user):
		self.release.append((u.reg_read(REGS[0]), u.reg_read(REGS[1]), self.m.read(DIRTY, 1),
			self.disk.blocks[self.volume.root][32]))


def start(stack, sections, entries, panel, v, image, disk):
	b = Guard(sections, entries, bytearray(image), False)
	b.connect(stack, panel, v, dict(disk), False)
	b.start(0x55)
	b.check()
	progress([b], 0, 0)
	return b


def absent(v, disk):
	# Remove only the recovery entry and release its single cluster on
	# a copy of the media before OK. Both the job and the EEPROM stay.
	root = bytearray(disk[v.root])
	root[32] = 0xe5
	disk[v.root] = bytes(root)
	for sector in (v.first, v.first+v.width):
		block = bytearray(disk[sector])
		link(block, v.fat, 4, 0)
		disk[sector] = bytes(block)


def confirm(b, disk, faults, missing):
	m, v = b.m, b.volume
	press([b], OPTIONS, 21)
	require(not b.paths and b.disk.blocks == disk)
	if missing:
		absent(v, b.disk.blocks)
		disk = dict(b.disk.blocks)
	b.watch()
	start, out = len(b.disk.transfers), len(b.uart)
	before = b.visits["q5_dispatch_command"]
	for n in faults:
		b.inject_at(n)
	order = (0,) if missing else ORDER[faults]
	survived = faults in SURVIVED
	error = survived or faults in PRIMARY
	press([b], OK, 1)
	expected = [(*steps(v)[step], 1, i in faults) for i, step in enumerate(order)]
	require(b.disk.transfers[start:] == expected, faults, b.disk.transfers[start:])
	require(b.lookups == [(VOLUME, b"/mks_pft.sys")]*order.count(0))
	require(not b.paths and not b.first_return)
	# At the first lookup of cluster 4, the directory write must already
	# have completed on disk. A cached 0xe5 alone cannot pass this test.
	require(b.release == ([(VOLUME, 4, 0, 0xe5)] if 2 in order else []))
	require(m.read(STATUS, 1) == 4 and m.read(FLAGS, 1) == 4 and not m.read(FILE+ACTIVE, 1))
	require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.read(RECORD, 1) == b.eeprom[0x44c] == 0xa8)
	require(b.uart[out:] == [b"", b"", b"", ERROR if error else b""])
	if faults in ((1, 2), (0, 2, 3)):
		require(m.read(DIRTY, 2) == 1 and m.read(SECTOR) == v.root)
	elif faults == (3,):
		require(m.read(DIRTY, 2) == 0x101 and m.read(SECTOR) == v.first)
	else:
		require(not m.read(DIRTY, 2))
	# Run the real poll. No request or result is written by the test.
	for i in range(2):
		foreground([b], ("confirmed stop", i))
		require(not m.read(FILE) and not m.read(LOCKS) and not m.read(STATUS, 1))
		require(not m.read(FLAGS, 1) and not m.read(FILE+ACTIVE, 1) and not b.played)
		require(m.read(PAGE, 1) == 1 and m.read(RECORD, 1) == b.eeprom[0x44c] == 0xa9)
		require(not b.uart[-1] and not b.paths and b.disk.transfers[start:] == expected)
		require(b.visits["q5_dispatch_command"] == before)
	require(b.served.count(2) == len(faults))
	if missing:
		require(b.disk.blocks == disk)
	else:
		freed = not error
		retained(b, disk, survived, freed, freed and faults != (4,))
		if faults == (5,) or error:
			require(b.disk.blocks[v.base+1] == disk[v.base+1])
		else:
			require(b.disk.blocks[v.base+1] != disk[v.base+1])
	b.check()
	return b"".join(b.uart[out:])


def exercise(sections, entries, panel, faults, missing=False):
	v, image, disk = example()
	survived = faults in SURVIVED
	with ExitStack() as stack:
		b = start(stack, sections, entries, panel, v, image, disk)
		response = confirm(b, disk, faults, missing)
		# Only persist the real outputs of the first start.
		image, disk = bytes(b.eeprom), dict(b.disk.blocks)
		irqs = len(b.served)
		retries = len(b.lookups)-1
		writes = sum(t[0] and t[1] == v.root for t in b.disk.transfers)
	with ExitStack() as stack:
		b = boot(stack, sections, entries, panel, v, bytearray(image), disk)
		m = b.m
		require(response == (ERROR if survived or faults in PRIMARY else b""))
		require(not m.read(FILE+ACTIVE, 1) and not b.played and b.disk.blocks == disk)
		if survived:
			require(b.seeks == [(SAVED_AT, 0, SAVED_AT, 0, 0), (RESTART, RESTART+len(MOVE), RESTART, 0, 1)])
			require(b.opens[-1] == (JOB, 1) and m.read(RECORD, 1) == b.eeprom[0x44c] == 0xa8)
			require(m.read(STATUS, 1) == 4 and m.read(PAGE, 1) == 6)
			progress([b], 0, 0)
		else:
			require(b.opens[-1] == (PFT, 1) and not b.seeks)
			require(m.read(RECORD, 1) == b.eeprom[0x44c] == 0xa9 and m.read(PAGE, 1) == 1)
			require(not m.read(FILE) and not m.read(LOCKS) and not m.read(STATUS, 1))
		b.check()
		return dict(boots=2, stops=1, faults=len(faults), retries=retries, flush_retries=int(writes == 2),
			home=int(not survived), paused=int(survived), missing=int(missing), reports=int(bool(response)),
			sdio=irqs+len(b.served), different_fats=int(faults == (4,)))


def verify(sections, entries):
	panel = ControlPanel(sections, entries)
	total = Counter()
	for faults in ORDER:
		total.update(exercise(sections, entries, panel, faults))
	total.update(exercise(sections, entries, panel, (), True))
	return dict(total)
