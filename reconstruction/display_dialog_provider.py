"""Follow the confirmation window after a card exchange or a missing recovery job."""
from contextlib import ExitStack

from display_action_provider import MOUNT, REMOVE, PanelCard, action, mounted
from display_leveling import MENU, PAGE, UI
from display_print_test import PRINT
from display_prompts import DIALOG
from machine import REGS, require
from recovery_service_test import Recovery, fixture
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import ROOT, press
from sd_board_complete import foreground
from sd_board_job import ControlPanel, OPTIONS
from sd_board_mount import NAMES
from sd_board_restore import media
from sd_board_resume import DONE, JOB
from sd_board_select import CANCEL, OK, choose
from sd_board_swap import card
from sd_browser_page import NAMES as ROW_NAMES, ROWS
from sd_browser_start import CURSOR, PATH
from sd_command_service import SELECTED
from sd_files import FILE, POSITION, link
from sd_position import ACTIVE, OFFSET, RECORD
from sd_profile import PATH as PROFILE
from sd_reopen import STATUS
from storage_replies import PAGE as SCAN, SELECT, START


class DialogCard(PanelCard):
	def stop(self, u, pc, width, stage):
		if u.reg_read(REGS[0]) == SCAN:
			require(u.reg_read(REGS[1]) == FILE)
			self.scans.append((self.m.string(PATH), self.m.read(CURSOR), self.m.read(ROWS, 1)))
			return
		super().stop(u, pc, width, stage)


def idle(b):
	m = b.m
	require(not m.read(FILE) and not m.read(LOCKS) and not m.read(FILE+ACTIVE, 1))
	require(not m.read(STATUS, 1) and not b.masked)
	b.check()


def exchange(stack, sections, entries, panel, content):
	volume = card(b"M114\nM105\n")
	b = DialogCard(sections, entries, bytes(2048), False)
	b.connect(stack, panel, volume, volume.blocks, False)
	b.start(0x5c)
	boards, m = [b], b.m
	b.send(b"M114\n")
	press(boards, (270, 125), 2)
	require(b.scans == [(ROOT, 0, 0), (ROOT, 1, 0), (ROOT, 2, 1)])
	require(m.read(ROWS, 1) == 1 and m.string(ROW_NAMES) == JOB)
	choose(boards, (30, 65), JOB)
	# Only change the device's sector image between removal and insertion.
	# Leave the displayed filename, FAT cache and job object alone.
	action(b, REMOVE)
	new = card(content)
	b.disk.blocks = dict(new.blocks)
	action(b, MOUNT)
	mounted(b)
	require(m.read(PAGE, 1) == 21 and m.read(DIALOG, 1) == 1 and m.string(SELECTED) == JOB)
	before = len(b.opens)
	count = b.visits["q5_dispatch_command"]
	press(boards, OK, 3)
	require(b.dialogs == [(SELECT, JOB)]+([(START, JOB)] if content is not None else []))
	require(b.opens[before:] == [(JOB, 1)] and m.read(MENU, 51) == 3)
	require(b.uart[-1] == b"FlowMultiply:100\r\nSpeedMultiply:100\r\n")
	require(m.read(PRINT+5, 1) == 1 and m.read(UI+0x1e4) == m.read(UI+0x1e8) == 100)
	require(m.read(POSITION) == m.read(FILE+OFFSET) == 0)
	if content is None:
		# The caller starts its clock before it learns that selection failed.
		idle(b)
		require(not m.read(FILE+0x45c))
		for _ in range(2):
			foreground(boards, "idle after failed selection")
			require(not b.uart[-1] and b.visits["q5_dispatch_command"] == count)
			idle(b)
		press(boards, OPTIONS, 1)
		require(m.read(PRINT+5, 1) == 1)
	else:
		require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.read(LOCKS+10, 2) == 1)
		require(m.read(FILE+ACTIVE, 1) == m.read(STATUS, 1) == 1 and m.read(FILE+0x45c) == len(content))
		for k, prefix in enumerate((b"FIRMWARE_NAME:", b"X:", b"T:"), 1):
			foreground(boards, prefix)
			require(b.uart[-1].startswith(prefix) and m.read(POSITION) == m.read(FILE+OFFSET) == 5*k)
		foreground(boards, "end of replacement file")
		require(b.uart[-1] == DONE and b.visits["q5_dispatch_command"] == count+3)
		require(m.read(RECORD, 1) == b.eeprom[0x44c] == 0xa9)
		press(boards, OPTIONS, 1)
	idle(b)
	require(b.disk.blocks == new.blocks and not any(op[0] for op in b.disk.transfers))


def cancel_recovery(sections, entries, panel):
	vol = media()
	image, disk = fixture(vol)
	# Leave the recovery entry present, but remove the saved job from the directory.
	root = bytearray(disk[vol.root])
	root[64] = 0xe5
	disk[vol.root] = bytes(root)

	def start(stack):
		b = Recovery(sections, entries, bytearray(image), False)
		b.connect(stack, panel, vol, dict(disk), False)
		b.start(0x55)
		mounted(b)
		idle(b)
		return b

	with ExitStack() as stack:
		b = start(stack)
		m = b.m
		require(b.opens == [(p, 1) for p in (PROFILE, *NAMES, JOB)] and b"file.open failed" in b.uart[0])
		require(m.read(PAGE, 1) == 21 and m.read(DIALOG, 1) == 2 and m.string(SELECTED) == JOB)
		prior = bytes(b.eeprom)
		first = b.chip.access.copy()
		press([b], OK, 21)
		require(b.answers == [JOB] and b.opens[-2:] == [(JOB, 1)]*2 and not b.seeks)
		require(m.read(DIALOG, 1) == 2 and m.read(RECORD, 1) == b.eeprom[0x44c] == 0xa8)
		require(b.disk.blocks == disk and b.eeprom == prior)
		idle(b)
		press([b], CANCEL, 1)
		idle(b)
		first["write", 0x44c] += 1
		require(b.chip.access == first and b.answers == [JOB] and not b.seeks)
		require(b.eeprom == prior[:0x44c]+b"\xa9"+prior[0x44d:] and m.read(RECORD, 1) == 0xa9)
		written = [n for write, n, _, _ in b.disk.transfers if write]
		require(written == [vol.root, vol.first, vol.first+vol.width, vol.base+1])
		root[32] = 0xe5
		require(b.disk.blocks[vol.root] == root)
		fat = bytearray(disk[vol.first])
		link(fat, vol.fat, 4, 0)
		require(b.disk.blocks[vol.first] == b.disk.blocks[vol.first+vol.width] == fat)
		require({n for n, data in b.disk.blocks.items() if disk.get(n) != data} == set(written))
		require(not b.visits["q5_resume_print"] and b.visits["q5_fat_unlink"] == 1)
		image, disk = b.eeprom, b.disk.blocks
	with ExitStack() as stack:
		b = start(stack)
		foreground([b], "after cancel and reset")
		idle(b)
		require(b.m.read(PAGE, 1) == 1 and not b.answers and not b.seeks)
		require(b.opens == [(p, 1) for p in (PROFILE, *NAMES)] and b.m.read(RECORD, 1) == 0xa9)
		require(not b.visits["q5_dispatch_command"] and b.disk.blocks == disk and b.eeprom == image)


def verify(sections, entries):
	panel = ControlPanel(sections, entries)
	for content in (None, b"M115\nM114\nM105\n"):
		with ExitStack() as stack:
			exchange(stack, sections, entries, panel, content)
	cancel_recovery(sections, entries, panel)
	return dict(selections=2, starts_by_touch=1, reports=3, recovery_retries=1, cancels=1, reboots=1)
