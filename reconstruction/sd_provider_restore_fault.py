"""Interrupt the first resumed line while a real recovery file is present."""
from collections import Counter
from contextlib import ExitStack

from unicorn import arm_const as arm

from display_dispatch_test import FLAGS
from display_leveling import PAGE
from machine import REGS, require
from receiver import LENGTH
from recovery_service_test import Recovery, fixture
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import press
from sd_board_complete import foreground
from sd_board_irq import END
from sd_board_job import ControlPanel, TOGGLE, history
from sd_board_restore import CHAIN, JOB, LINES, MOVE, RESTART, SAVED_AT, media, progress
from sd_board_retry_queue import enqueue
from sd_board_resume import FAN
from sd_command_service import SELECTED
from sd_files import FILE, POSITION
from sd_names import short_entry
from sd_position import ACTIVE, OFFSET, RECORD
from sd_reopen import STATUS
from sd_scan import LINE, SLOT
from storage_replies import RETRY, request


NEXT = b"G1 X3 Y4 E5 F1200\n"
SECOND = RESTART+sum(map(len, LINES[:3]))


class Interrupted(Recovery):
	def connect(self, *args):
		self.retries = []
		self.played = []
		self.change = None
		self.inject = None
		self.failed = None
		super().connect(*args)
		self.at(self.entries["q5_file_read"], self.reading)
		self.at(self.entries["q5_dispatch_command"], self.dispatch)

	def identify(self, u, pc, width, unused):
		if self.failed is not None and not len(self.starts) % 2:
			require(len(self.starts) == 2, "unexpected retry")
			if self.change:
				root = bytearray(self.disk.blocks[self.volume.root])
				if self.change == "missing":
					root[64] = 0xe5
				else:
					require(self.change == "empty")
					root[64:96] = short_entry(b"PRINT   GCO", 0, 0)
				self.disk.blocks[self.volume.root] = bytes(root)
		super().identify(u, pc, width, unused)

	def reading(self, u, pc, width, user):
		if self.inject is None or u.reg_read(REGS[0]) != FILE or self.m.read(POSITION) != 1024:
			return
		require(self.m.read(FILE+OFFSET) == 1024 and self.m.read(LENGTH, 1) == 3)
		self.failure = len(self.served)+self.inject
		self.failed = len(self.disk.transfers)+self.inject
		self.fault, self.inject = 2, None

	def dispatch(self, u, pc, width, user):
		if u.reg_read(REGS[0]) == SLOT and self.m.read(SLOT+89, 1):
			m = self.m
			self.played.append((m.string(LINE), m.read(POSITION), m.read(FILE+OFFSET)))

	def stop(self, u, pc, width, stage):
		if u.reg_read(REGS[0]) != RETRY:
			return super().stop(u, pc, width, stage)
		m = self.m
		require(request(m, False, stage) == RETRY)
		self.retries.append((m.read(FLAGS, 1), m.read(FILE), m.read(LOCKS), m.read(POSITION),
			m.read(FILE+OFFSET), m.read(LENGTH, 1), m.read(RECORD, 1)))

	def check(self):
		if self.failed is None:
			return super().check()
		require(not self.pending and not self.suspended and not self.u.reg_read(arm.UC_ARM_REG_PRIMASK))
		failed = [i for i, t in enumerate(self.disk.transfers) if t[-1]]
		require(failed == [self.failed], failed, self.failed)
		expected = [END]*(len(self.disk.transfers)-len(self.masked))
		expected[self.failure] = 2
		require(self.served == expected and self.visits["q5_sdio_irq"] == len(self.served))


def boot(stack, sections, entries, panel, volume, image, disk):
	b = Interrupted(sections, entries, bytearray(image), False)
	b.connect(stack, panel, volume, dict(disk), False)
	b.start(0x55)
	b.check()
	return b


def example():
	volume = media()
	image, disk = fixture(volume)
	# Install a second eligible move after M400 and M106. The initial
	# scan must find the earlier move at 1021. The next boot can find
	# this move even if the retained position was inside the M400 line.
	sector = volume.data+(CHAIN[1]-2)*volume.size
	data = bytearray(disk[sector])
	at = SECOND-1024
	data[at:at+len(NEXT)] = NEXT
	disk[sector] = bytes(data)
	return volume, image, disk


def setup(b):
	m = b.m
	require(m.read(PAGE, 1) == 6 and m.read(STATUS, 1) == 4 and m.string(SELECTED) == JOB)
	require(b.seeks == [(SAVED_AT, 0, SAVED_AT, 0, 0), (RESTART, RESTART+len(MOVE), RESTART, 0, 1)])
	require(m.read(RECORD, 1) == b.eeprom[0x44c] == 0xa8 and not b.played)
	progress([b], 0, 0)
	press([b], TOGGLE, 5)
	require(m.read(FLAGS, 1) == 2 and not m.read(FILE+ACTIVE, 1))


def count(b):
	b.check()
	return Counter(boots=1, seeks=len(b.seeks), commands=len(b.played), sdio=len(b.served),
		masked=len(b.masked), failures=int(b.failed is not None), retry_calls=len(b.retries))


def exercise(sections, entries, panel, fault, change):
	vol, image, disk = example()
	sector = vol.data+2*vol.size
	next_sector = vol.data+(CHAIN[1]-2)*vol.size
	saved = RESTART
	with ExitStack() as stack:
		b = boot(stack, sections, entries, panel, vol, image, disk)
		m = b.m
		setup(b)
		if change:
			enqueue([b], 1108)
		b.inject, b.change = fault, change
		foreground([b], "resumed read")
		if fault is not None:
			require(b.disk.transfers[b.failed] == (False, next_sector if fault else vol.first, 1, True))
		require(b.disk.blocks[sector].startswith(b"P:1021|") and b"|Z:1.00|" in b.disk.blocks[sector])
		if change:
			# Queue only, without invoking the dialog that removes the file.
			empty = change == "empty"
			handle = VOLUME if empty else 0
			position = 0 if empty else 1024
			require(b.retries == [(4, handle, handle, position, 1024, 0 if empty else 3, 0xa8)])
			require(b.seeks[2:] == ([(RESTART, 0, 1024, 1, 0)] if empty else []))
			require(not m.read(FILE) and not m.read(LOCKS) and not m.read(STATUS, 1))
			require(not m.read(FILE+ACTIVE, 1) and not m.read(FLAGS, 1) and not m.read(LENGTH, 2))
			require(m.read(POSITION) == position and m.read(FILE+OFFSET) == 1024)
			require(m.read(RECORD, 1) == b.eeprom[0x44c] == 0xa9 and not b.played)
			history(m, [])
			foreground([b], "stopped")
			require(not b.played and m.read(RECORD, 1) == b.eeprom[0x44c] == 0xa9)
		else:
			delta = 0 if fault is None else 3
			require(not b.retries and b.seeks[2:] == ([(RESTART, 0, 1024, 1, 0)] if delta else []))
			saved = RESTART+len(MOVE)+delta
			foreground([b], LINES[1])
			foreground([b], LINES[2])
			at = RESTART
			for i, line in enumerate(LINES[:3]):
				at += len(line)
				require(b.played[i] == (line[:-1], at, at+delta))
			require(len(b.played) == 3 and m.read(FAN, 1) == 73 and m.read(FILE+ACTIVE, 1) == 1)
			history(m, [saved])
			require(b.disk.blocks[sector].startswith(b"P:%d|" % saved) and b"|Z:2.00|" in b.disk.blocks[sector])
			require(m.read(RECORD, 1) == b.eeprom[0x44c] == 0xa8)
		writes = [n for write, n, size, fail in b.disk.transfers if write]
		require(writes == [sector, vol.root]*(1 if change else 2))
		total = count(b)
		image, disk = b.eeprom, dict(b.disk.blocks)
	if change:
		# Restore only the job entry on the card. Keep the actual recovery
		# file left by this test and the EEPROM image taken after Stop.
		root = bytearray(disk[vol.root])
		root[64:96] = vol.blocks[vol.root][64:96]
		disk[vol.root] = bytes(root)
	with ExitStack() as stack:
		b = boot(stack, sections, entries, panel, vol, image, disk)
		m = b.m
		at, line = (RESTART, MOVE) if change else (SECOND, NEXT)
		require(m.read(RECORD, 1) == b.eeprom[0x44c] == 0xa8 and m.read(RECORD+0x24) == saved)
		require(b.seeks == [(saved, 0, saved, 0, 0), (at, at+len(line), at, 0, 1)])
		require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.read(FILE+OFFSET) == m.read(POSITION) == at)
		require(m.read(PAGE, 1) == 6 and m.read(STATUS, 1) == 4 and not m.read(FILE+ACTIVE, 1))
		require(not b.played and b.disk.blocks == disk)
		require((b"Error:Format error\r\n" in b.uart[0]) == (saved == 1045))
		if not change:
			press([b], TOGGLE, 5)
			foreground([b], "next eligible move")
			require(b.played == [(line[:-1], at+len(line), at+len(line))])
			history(m, [at+len(line)])
		total.update(count(b))
	return total


def verify(sections, entries):
	panel = ControlPanel(sections, entries)
	total = Counter()
	for fault, change in ((None, None), (0, None), (1, None), (0, "missing"), (1, "empty")):
		total.update(exercise(sections, entries, panel, fault, change))
	return dict(total)
