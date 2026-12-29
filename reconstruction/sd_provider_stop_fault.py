"""Follow the confirmation dialog's unlink and the next print poll through reset."""
from collections import Counter
from contextlib import ExitStack

from display_dispatch_test import FLAGS
from display_leveling import PAGE
from machine import REGS, require
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import press
from sd_board_complete import foreground
from sd_board_job import OPTIONS, OK, ControlPanel
from sd_board_mount import PFT
from sd_board_restore import JOB, MOVE, RESTART, SAVED_AT, progress
from sd_files import FILE, link
from sd_position import ACTIVE, RECORD
from sd_provider_restore_fault import boot, count, example
from sd_reopen import STATUS


def confirmed(b, index):
	m, vol = b.m, b.volume
	press([b], OPTIONS, 21)
	before = len(b.disk.transfers)
	if index is not None:
		b.failure = len(b.served)+index
		b.failed = before+index
		b.fault = 2
	names = []

	def unlink(u, pc, width, unused):
		names.append(m.string(u.reg_read(REGS[0])))

	b.at(b.entries["q5_fat_unlink"], unlink)
	press([b], OK, 1)
	require(names == [PFT], names)
	steps = [(False, vol.root), (True, vol.root), (False, vol.first), (True, vol.first),
		(True, vol.first+vol.width), (True, vol.base+1)]
	if index in (0, 1, 2, 3):
		steps = steps[:index+1]
	expected = [(write, n, 1, i == index) for i, (write, n) in enumerate(steps)]
	require(b.disk.transfers[before:] == expected, index, b.disk.transfers[before:])
	require(m.read(STATUS, 1) == 4 and m.read(FLAGS, 1) == 4 and not m.read(FILE+ACTIVE, 1))
	require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.read(RECORD, 1) == b.eeprom[0x44c] == 0xa8)
	require(m.read(VOLUME+4, 1) == int(index in (1, 3)))
	# No active state, error return or action bit is written by the test.
	for _ in range(2):
		foreground([b], "stop poll")
		require(not m.read(FILE) and not m.read(LOCKS) and not m.read(STATUS, 1))
		require(not m.read(FLAGS, 1) and not m.read(FILE+ACTIVE, 1) and not b.played)
		require(m.read(PAGE, 1) == 1 and m.read(RECORD, 1) == b.eeprom[0x44c] == 0xa9)
		require(not b.uart[-1] and names == [PFT] and b.disk.transfers[before:] == expected)


def exercise(sections, entries, panel, index):
	vol, image, disk = example()
	survived = index in (0, 1)
	with ExitStack() as stack:
		b = boot(stack, sections, entries, panel, vol, image, disk)
		progress([b], 0, 0)
		require(b.m.read(STATUS, 1) == 4 and b.m.read(PAGE, 1) == 6)
		confirmed(b, index)
		expected = bytearray(disk[vol.root])
		if not survived:
			expected[32] = 0xe5
		require(b.disk.blocks[vol.root] == bytes(expected))
		released = bytearray(disk[vol.first])
		link(released, vol.fat, 4, 0)
		# The two FAT copies can differ after the mirror write fails.
		for copy in (0, 1):
			sector = vol.first+copy*vol.width
			freed = index not in (0, 1, 2, 3) and not (copy and index == 4)
			require(b.disk.blocks[sector] == (bytes(released) if freed else disk[sector]))
		if index == 5:
			require(b.disk.blocks[vol.base+1] == disk[vol.base+1])
		total = count(b)
		image, disk = b.eeprom, b.disk.blocks
	with ExitStack() as stack:
		b = boot(stack, sections, entries, panel, vol, image, disk)
		m = b.m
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
		total.update(count(b))
	total.update(stops=1, home=int(not survived), paused=int(survived))
	return total


def verify(sections, entries):
	panel = ControlPanel(sections, entries)
	total = Counter()
	for index in (None, 0, 1, 2, 3, 4, 5):
		total.update(exercise(sections, entries, panel, index))
	require(total["boots"] == 14 and total["commands"] == 0 and total["paused"] == 2)
	return dict(total)
