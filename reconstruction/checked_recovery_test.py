"""Confirm recovery against a shortened job and failed seeks in the C service link."""
from contextlib import ExitStack
from struct import pack_into

from unicorn import arm_const as arm

from display_leveling import MENU, PAGE
from display_print_test import PRINT
from display_recovery_choice import source
from display_recovery_eof_choice import ScanBoard, control, prompt, touch
from machine import REGS, require
from sd_blocks import LOCKS, VOLUME
from sd_board_irq import END
from sd_board_job import ControlPanel, OK
from sd_board_restore import CHAIN, MOVE, RESTART, SAVED_AT, media
from sd_board_resume import DONE, JOB
from sd_files import FILE, POSITION
from sd_media import Disk
from sd_position import ACTIVE, OFFSET, RECORD
from sd_reopen import STATUS

FAILED = b"Error:SD recovery failed\r\n"


class SeekFault(ScanBoard):
	def check(self):
		if self.case != "second" or not self.masked:
			return super().check()
		# The final read uses a supplied DMA error byte with IRQs masked.
		require(not self.pending and not self.suspended and not self.u.reg_read(arm.UC_ARM_REG_PRIMASK))
		require(self.served == [END]*(len(self.disk.transfers)-len(self.masked)))
		require(self.visits["q5_sdio_irq"] == len(self.served))
		require([x[-1] for x in self.disk.transfers] == [False]*(len(self.disk.transfers)-1)+[True])

	def seeking(self, u, pc, width, user):
		super().seeking(u, pc, width, user)
		if u.reg_read(REGS[0]) == FILE and self.case == "first" and len(self.seeks) == 1:
			# The first seek can use the normal SDIO error handler.
			self.failure = len(self.served)
			self.fault = 2

	def transfer(self):
		if self.u.reg_read(arm.UC_ARM_REG_PRIMASK) and self.case == "second" and len(self.seeks) == 2:
			location = self.volume.data+(CHAIN[0]-2)*self.volume.size+1
			self.disk.fail = (False, location)
			result = Disk.transfer(self.disk)
			require(self.disk.transfers[-1] == (False, location, 1, True))
			self.masked.append(location)
			return result
		return super().transfer()


def parked(b):
	m = b.m
	require(not m.read(FILE+ACTIVE, 1) and not m.read(PRINT+5, 1))
	marker = 0xa9 if b.case == "exact" else 0xa8
	require(m.read(RECORD, 1) == b.eeprom[0x44c] == marker)
	if b.case == "valid":
		require(m.read(PAGE, 1) == 6 and m.read(STATUS, 1) == 4)
		require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.read(LOCKS+10, 2) == 1)
		require(m.read(POSITION) == m.read(FILE+OFFSET) == RESTART)
	else:
		require(m.read(PAGE, 1) == m.read(MENU, 1) == 1 and not m.read(MENU+50, 1))
		require(not m.read(FILE) and not m.read(LOCKS) and not m.read(LOCKS+10, 2))
		require(not m.read(STATUS, 1) and b.visits["q5_menu_01"] == 1)


def trial(sections, entries, panel, case):
	vol = media()
	image, disk = source(vol, True, True)
	offset = SAVED_AT
	if case == "first":
		# An unaligned seek must load a sector before the scan begins.
		offset += 1
		sector = vol.data+2*vol.size
		disk[sector] = disk[sector].replace(b"P:512|", b"P:513|")
	if case in ("short", "exact"):
		root = bytearray(disk[vol.root])
		pack_into("<I", root, 64+28, SAVED_AT-(case == "short"))
		disk[vol.root] = bytes(root)
	with ExitStack() as stack:
		b = SeekFault(sections, entries, bytearray(image), False)
		b.case = case
		b.connect(stack, panel, vol, dict(disk), False)
		b.start(0x55)
		b.check()
		b.observe()
		prompt(b)
		require(not b.seeks and not b.m.read(FILE) and not b.m.read(LOCKS))
		require(b.m.read(RECORD+36) == offset)
		touch(b, OK)
		require(b.answers == [JOB] and b.opens[-1] == (JOB, 1))
		expected = [] if case == "short" else [(offset, 0, offset, 0, 0)]
		results = [] if case == "short" else [(int(case == "first"), 0)]
		if case in ("second", "valid"):
			expected.append((RESTART, RESTART+len(MOVE), RESTART, 0, 1))
			results.append((int(case == "second"), 1))
		require(b.seeks == expected)
		require([row[2:] for row in b.trace if row[:2] == ("return", "file_seek")] == results)
		require(b.visits["q5_resume_print"] == int(case not in ("short", "first")))
		if case == "valid":
			require(not b.uart[-1])
			ready = b.trace.index(("return", "resume_print", 0, 0))
			require(not any(row[0] == "heat" for row in b.trace[:ready]))
			require({row[1] for row in b.trace[ready:] if row[0] == "heat"} == {"bed", "tool", "display"})
		else:
			require(b.uart[-1] == (DONE if case == "exact" else b"")+FAILED)
		if case != "exact":
			require(b.disk.blocks == disk and not any(x[0] for x in b.disk.transfers))
		if case == "first":
			require(b.served[-1] == 2 and b.disk.transfers[-1][-1])
		control(b, case == "valid", parked)


def verify(sections, entries):
	panel = ControlPanel(sections, entries)
	for case in ("short", "exact", "first", "second", "valid"):
		trial(sections, entries, panel, case)
	return dict(short=1, eof=1, failed_first=1, failed_final=1, accepted=1, reports=5)
