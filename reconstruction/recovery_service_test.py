"""Check confirmation, both seeks and the recovery record after an accepted Stop."""
from contextlib import ExitStack

from display_leveling import PAGE
from display_prompts import DIALOG
from machine import REGS, require
from provider_test import LinkedResponses
from sd_blocks import LOCKS, VOLUMES
from sd_board_browser import press
from sd_board_complete import foreground
from sd_board_job import OPTIONS, OK, TOGGLE, ControlPanel
from sd_board_mount import NAMES, SAVED
from sd_board_restore import CHAIN, JOB, LINES, MOVE, RESTART, SAVED_AT, SeekBoard, media, progress
from sd_browser_event import SELECTED
from sd_command_service import CARD_COMMAND, request
from sd_files import FILE, link
from sd_names import short_entry
from sd_position import ACTIVE, MOUNTED, RECORD
from sd_profile import PATH
from sd_reopen import STATUS
from storage_replies import RECOVER


class Recovery(LinkedResponses, SeekBoard):
	executable = "application_services.elf"

	def connect(self, *args):
		super().connect(*args)
		self.request = False

	def configuration(self):
		require(self.m.read(0x2000a44c, 1) == 0)

	def stop(self, u, pc, width, stage):
		if u.reg_read(REGS[0]) == CARD_COMMAND:
			require(request(self.m)[0] in (21, 22))
			return
		if u.reg_read(REGS[0]) == RECOVER:
			# Observe the path at the recovery call. The service must supply
			# a real handle. Its caller owns the offset and both seeks.
			self.answers.append(self.m.string(SELECTED))
			return
		super().stop(u, pc, width, stage)


def fixture(volume):
	# A generated FAT32 card with a fragmented job. Place the recovery
	# file in the empty slot and a free cluster, before the first boot.
	disk = dict(volume.blocks)
	root = bytearray(disk[volume.root])
	root[32:64] = short_entry(b"MKS_PFT SYS", 4, 100)
	disk[volume.root] = bytes(root)
	fat = bytearray(disk[volume.first])
	link(fat, volume.fat, 4, 0xfffffff)
	disk[volume.first] = disk[volume.first+volume.width] = bytes(fat)
	line = SAVED.rstrip(b"\0").replace(b"P:0|", b"P:%d|" % SAVED_AT)
	disk[volume.data+2*volume.size] = line.ljust(512, b"\0")
	image = bytearray(2048)
	image[0x474:0x494] = JOB.ljust(32, b"\0")
	return image, disk


def check_media(b):
	vol, disk = b.volume, b.disk.blocks
	# Unlike the test with a supplied paused state, this service sets
	# running status. The foreground saves twice as the height changes.
	sector = vol.data + 2*vol.size
	writes = [n for write, n, size, fail in b.disk.transfers if write]
	require(writes == [sector, vol.root]*2 + [vol.root, vol.first, vol.first+vol.width, vol.base+1])
	require(disk[sector].startswith(b"P:1042|") and b"|Z:2.00|" in disk[sector][:100])
	require(disk[vol.root][32] == 0xe5 and disk[vol.root][64:] == vol.blocks[vol.root][64:])
	# link() deliberately supplies a nonzero reserved nibble. A FAT32
	# deletion clears the low 28 bits and preserves those top four bits.
	expected = bytearray(vol.blocks[vol.first])
	link(expected, vol.fat, 4, 0)
	require(disk[vol.first] == disk[vol.first+vol.width] == bytes(expected))
	for cluster in CHAIN:
		for i in range(vol.size):
			sector = vol.data + vol.size*(cluster-2) + i
			require(disk[sector] == vol.blocks[sector])


def exercise(sections, entries, panel, reinsert, confirm_recovery):
	volume = media()
	image, disk = fixture(volume)

	def boot(stack, recover):
		b = Recovery(sections, entries, bytearray(image), False)
		card = dict(disk)
		if recover and reinsert:
			# The recovery entry exists, but the job is absent from the
			# first card. Do not supply a mount flag or open file in RAM.
			root = bytearray(card[volume.root])
			root[64] = 0xe5
			card[volume.root] = bytes(root)
		b.connect(stack, panel, volume, card, False)
		b.start(0x55)
		b.check()
		expected = (PATH, *NAMES, JOB) if recover and not confirm_recovery else (PATH, *NAMES)
		require(b.opens == [(p, 1) for p in expected])
		require(b.m.read(FILE+MOUNTED, 1))
		return b

	with ExitStack() as stack:
		b = boot(stack, True)
		boards = [b]
		m = b.m
		require(m.read(RECORD, 1) == b.eeprom[0x44c] == 0xa8)
		if reinsert or confirm_recovery:
			require(m.read(PAGE, 1) == 21 and m.read(DIALOG, 1) == 2 and not m.read(FILE))
			require(not b.seeks and (b"file.open failed" in b.uart[0]) == (not confirm_recovery))
			require(not b.visits["q5_resume_position"] and not b.visits["q5_resume_print"])
		if reinsert:
			b.send(b"M22\n")
			require(not m.read(VOLUMES+4) and not m.read(FILE+MOUNTED, 1))
			b.disk.blocks[volume.root] = disk[volume.root]
			b.send(b"M21\n")
			require(m.read(FILE+MOUNTED, 1) and m.read(PAGE, 1) == 21)
		if reinsert or confirm_recovery:
			press(boards, OK, 6)
		require(b.answers == ([JOB] if reinsert or confirm_recovery else []) and b.opens[-1] == (JOB, 1))
		require(m.read(STATUS, 1) == 4 and m.read(PAGE, 1) == 6)
		require(b.seeks == [(SAVED_AT, 0, SAVED_AT, 0, 0), (RESTART, RESTART+len(MOVE), RESTART, 0, 1)])
		progress(boards, 0, 0)
		press(boards, TOGGLE, 5)
		for index in range(2):
			foreground(boards, LINES[index])
			progress(boards, index+1, 1)
		press(boards, TOGGLE, 6)
		foreground(boards, "pause")
		progress(boards, 6, 0)
		press(boards, OPTIONS, 21)
		press(boards, OK, 1)
		progress(boards, 6, 0)
		require(m.read(RECORD, 1) == b.eeprom[0x44c] == 0xa8)
		for _ in range(2):
			foreground(boards, "acknowledged stop")
			progress(boards, 6, 0, False)
			require(not m.read(STATUS, 1) and m.read(RECORD, 1) == b.eeprom[0x44c] == 0xa9)
			require(b.visits["q5_dispatch_command"] == 6+2*reinsert)
		check_media(b)
		image, disk = b.eeprom, b.disk.blocks
	with ExitStack() as stack:
		b = boot(stack, False)
		m = b.m
		require(m.read(RECORD, 1) == 0xa9 and m.read(PAGE, 1) == 1 and not b.seeks)
		require(not m.read(FILE) and not m.read(LOCKS) and not m.read(FILE+ACTIVE, 1))
		require(not b.visits["q5_dispatch_command"] and b.eeprom == image and b.disk.blocks == disk)
	return dict(boots=2, seeks=2, commands=6+2*reinsert)


def verify(sections, entries, *, confirm_recovery=False):
	panel = ControlPanel(sections, entries)
	return {kind: exercise(sections, entries, panel, insert, confirm_recovery)
		for kind, insert in (("ready", False), ("reinsert", True))}
