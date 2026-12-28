"""Reboot the same generated card and EEPROM after recovery OK or Cancel."""
from contextlib import ExitStack
from itertools import product
from struct import pack

from display_action_provider import mounted
from display_dialog_provider import idle
from display_leveling import MENU, PAGE
from display_network_linked import object_at
from display_print_test import PRINT
from display_prompts import DIALOG
from display_selection_provider import second
from machine import FLASH, require
from recovery_service_test import Recovery, fixture
from sd_blocks import LOCKS, VOLUME, VOLUMES
from sd_board_browser import press
from sd_board_complete import foreground
from sd_board_job import ControlPanel
from sd_board_mount import NAMES
from sd_board_restore import CHAIN, DATA, RESTART, SAVED_AT, media
from sd_board_resume import JOB, MOVE
from sd_board_select import CANCEL, OK
from sd_command_service import SELECTED
from sd_files import FILE, POSITION, link
from sd_position import ACTIVE, MOUNTED, OFFSET, RECORD
from sd_profile import PATH as PROFILE
from sd_reopen import STATUS


COMPARE_PANEL_GUARDS = True
SAVED, CHANGED = (3, 7), (5, 4)
SEEKS = [(SAVED_AT, 0, SAVED_AT, 0, 0), (RESTART, RESTART+len(MOVE), RESTART, 0, 1)]
PAGES = {1: ((1,), 0x2000c9c8, 0x24f78), 6: ((3, 6), 0x2000c3c6, 0x26754),
	21: ((1, 21), DIALOG+4, 0x25960)}


def card(vol, source, pft, job, time):
	blocks = dict(source)
	root = bytearray(blocks[vol.root])
	fat = bytearray(blocks[vol.first])
	sector = vol.data+2*vol.size
	blocks[sector] = blocks[sector].replace(b"|h:0|m:0|", b"|h:%d|m:%d|" % time)
	if not pft:
		root[32] = 0xe5
		link(fat, vol.fat, 4, 0)
	if not job:
		root[64] = 0xe5
		for cluster in CHAIN:
			link(fat, vol.fat, cluster, 0)
	blocks[vol.root] = bytes(root)
	blocks[vol.first] = blocks[vol.first+vol.width] = bytes(fat)
	return blocks


def screen(b, page, time, marker):
	m = b.m
	mounted(b)
	require(m.read(PAGE, 1) == page and not m.read(FILE+ACTIVE, 1))
	require(m.cpu.mem_read(PRINT, 6) == pack("<H4B", *time, 0, 0, 0))
	require(m.read(RECORD, 1) == b.eeprom[0x44c] == marker)
	require(m.read(RECORD+0x24) == int.from_bytes(b.eeprom[0x470:0x474], "little") == SAVED_AT)
	require(b.eeprom[0x474:0x494] == JOB.ljust(32, b"\0"))
	pages, slot, callback = PAGES[page]
	require(tuple(b.u.mem_read(MENU, m.read(MENU+50, 1)+1)) == pages)
	window = m.read(slot, 2)
	require(window and m.read(object_at(m, window)+16) == FLASH+callback+1)
	if page == 6:
		require(m.read(STATUS, 1) == 4 and m.read(FILE) == m.read(LOCKS) == VOLUME)
		require(m.read(LOCKS+10, 2) == 1 and not m.read(LOCKS+12))
		require(m.string(SELECTED) == JOB and m.read(FILE+12) == len(DATA))
		require(m.read(POSITION) == m.read(FILE+OFFSET) == RESTART)
		require(b.seeks == SEEKS and b.visits["q5_resume_print"] == 1)
		bar = object_at(m, m.read(0x2000c3cc, 2))
		require(m.read(bar+22, 2) == window and m.read(bar+40) == 100*RESTART//len(DATA))
	else:
		idle(b)
		require(not b.seeks and not b.visits["q5_resume_print"])
		require(m.read(POSITION) == m.read(FILE+OFFSET) == 0)
		if page == 21:
			require(m.read(DIALOG, 1) == 2 and m.string(SELECTED) == JOB)
			for offset in (6, 12, 14):
				widget = object_at(m, m.read(DIALOG+offset, 2))
				require(m.read(widget+22, 2) == window)
				if offset == 6:
					require(m.string(object_at(m, m.read(widget+40, 2))) == m.string(m.read(0x2000ad50)))
	b.check()


def parked(b, page, time, marker):
	screen(b, page, time, marker)
	before = b.visits["q5_dispatch_command"]
	second(b)
	foreground([b], "one second on recovery screen")
	require(b.visits["q5_dispatch_command"] == before)
	screen(b, page, time, marker)


def sectors(b, supplied, removed):
	vol, disk = b.volume, b.disk.blocks
	written = [n for write, n, _, _ in b.disk.transfers if write]
	if not removed:
		require(not written and disk == supplied)
		return
	require(written == [vol.root, vol.first, vol.first+vol.width, vol.base+1])
	root = bytearray(supplied[vol.root])
	root[32] = 0xe5
	fat = bytearray(supplied[vol.first])
	link(fat, vol.fat, 4, 0)
	require(disk[vol.root] == root and disk[vol.first] == disk[vol.first+vol.width] == fat)
	require({n for n, data in disk.items() if supplied.get(n) != data} == set(written))


def scenario(sections, entries, panel, pft, job, ok):
	vol = media()
	initial, full = fixture(vol)
	first = card(vol, full, True, False, SAVED)
	replacement = card(vol, full, pft, job, CHANGED)

	def boot(stack, image, blocks, recover):
		b = Recovery(sections, entries, bytearray(image), False)
		b.connect(stack, panel, vol, dict(blocks), False)
		b.start(0x55)
		paths = (PROFILE, *NAMES, JOB) if recover else (PROFILE, *NAMES)
		require(b.opens == [(p, 1) for p in paths] and not b.answers)
		require(b.visits["q5_load_resume_file"] == 1 and b.visits["q5_resume_reopen"] == int(recover))
		return b

	with ExitStack() as stack:
		# The first card has the saved record and no matching job. It
		# produces a recovery prompt without any changes to live SRAM.
		b = boot(stack, initial, first, True)
		screen(b, 21, SAVED, 0xa8)
		require(b"file.open failed" in b.uart[0])
		original = bytes(b.eeprom)
		b.send(b"M22\n")
		require(not b.m.read(VOLUMES+4) and not b.m.read(FILE+MOUNTED, 1))
		b.disk.blocks = dict(replacement)
		b.send(b"M21\n")
		screen(b, 21, SAVED, 0xa8)
		require(not b.answers and b.eeprom == original)
		before = len(b.opens)
		first_access = b.chip.access.copy()
		page = (6 if job else 21) if ok else 1
		marker = 0xa8 if ok else 0xa9
		press([b], OK if ok else CANCEL, page)
		parked(b, page, SAVED, marker)
		require(b.m.string(SELECTED) == JOB)
		require(b.answers == ([JOB] if ok else []) and b.opens[before:] == ([(JOB, 1)] if ok else []))
		require(b.visits["q5_fat_unlink"] == int(not ok))
		if not ok:
			first_access["write", 0x44c] += 1
		require(b.chip.access == first_access)
		require(b.eeprom == original[:0x44c]+bytes([marker])+original[0x44d:])
		sectors(b, replacement, not ok and pft)
		image, disk = bytes(b.eeprom), dict(b.disk.blocks)

	with ExitStack() as stack:
		# Keep exactly the post-touch media and EEPROM. A missing record
		# cannot overwrite the bytes retained from the first card.
		b = boot(stack, image, disk, ok)
		time = (CHANGED if pft else SAVED) if ok else (0, 0)
		parked(b, page, time, marker)
		require((b"file.open failed" in b.uart[0]) == (ok and not job))
		require(not b.answers and not b.visits["q5_dispatch_command"])
		require(b.m.string(SELECTED) == (JOB if ok else b"notValid"))
		expected = bytearray(image)
		if ok and pft:
			expected[0x496], expected[0x49a] = CHANGED
		require(b.eeprom == expected)
		sectors(b, disk, False)


def verify(sections, entries, *, panel_guards=True):
	panel = ControlPanel(sections, entries)
	for pft, job, ok in product((False, True), repeat=3):
		scenario(sections, entries, panel, pft, job, ok)
	return dict(panel_guards=panel_guards, prompts=8, accepted=2, retried=2, cancels=4,
		restarts=8, at_home=4, paused=2, prompted_again=2, seeks=8)
