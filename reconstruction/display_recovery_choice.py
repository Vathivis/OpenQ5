"""Follow actual recovery OK and Cancel in the opt-in confirmation link."""
from contextlib import ExitStack
from struct import pack

from display_dialog_provider import idle
from display_leveling import MENU, PAGE
from display_missing_recovery_provider import PAGES, SAVED, SEEKS, card, screen, sectors
from display_network_linked import object_at
from display_print_test import PRINT
from display_prompts import DIALOG
from display_selection_provider import second
from machine import FLASH, require
from recovery_service_test import Recovery, fixture
from sd_board_browser import press
from sd_board_complete import foreground
from sd_board_job import ControlPanel
from sd_board_mount import NAMES
from sd_board_restore import media
from sd_board_resume import JOB
from sd_board_select import CANCEL, OK
from sd_command_service import SELECTED
from sd_files import FILE, POSITION
from sd_position import BED, HEATERS, OFFSET, RECORD, floating
from sd_profile import PATH as PROFILE


PROBES = [(p, 1) for p in (PROFILE, *NAMES)]
TEMPERATURES = (200, 65)


def source(vol, job, saved):
	image, full = fixture(vol)
	if not saved:
		image[0x474:0x494] = bytes(32)
	disk = card(vol, full, True, job, SAVED)
	sector = vol.data+2*vol.size
	disk[sector] = disk[sector].replace(b"T0:0.00|B:0.00|", b"T0:200.00|B:65.00|")[:512]
	return image, disk


def examine(b, page, name, cold=False):
	m = b.m
	timer = (0, 0) if cold and page == 1 else SAVED
	marker = 0xa9 if page == 1 else 0xa8
	require(m.string(SELECTED) == (b"notValid" if cold and page == 1 else name))
	require(b.eeprom[0x474:0x494] == name.ljust(32, b"\0"))
	if name:
		screen(b, page, timer, marker)
	else:
		idle(b)
		require(m.read(PAGE, 1) == page and not b.seeks)
		require(m.cpu.mem_read(PRINT, 6) == pack("<H4B", *timer, 0, 0, 0))
		require(m.read(RECORD, 1) == b.eeprom[0x44c] == marker)
		require(m.read(POSITION) == m.read(FILE+OFFSET) == 0)
		pages, slot, callback = PAGES[page]
		require(tuple(b.u.mem_read(MENU, m.read(MENU+50, 1)+1)) == pages)
		handle = m.read(slot, 2)
		require(handle and m.read(object_at(m, handle)+16) == FLASH+callback+1)
		if page == 21:
			require(m.read(DIALOG, 1) == 2)
			for offset in (12, 14):
				button = object_at(m, m.read(DIALOG+offset, 2))
				require(m.read(button+22, 2) == handle)
	require(b.visits["q5_resume_position"] == b.visits["q5_resume_print"] == int(page == 6))
	require(not b.visits["q5_print_time_start"])


def boot(stack, sections, entries, panel, vol, image, disk, name, prompt):
	b = Recovery(sections, entries, bytearray(image), False)
	b.connect(stack, panel, vol, dict(disk), False)
	b.start(0x55)
	# The normal boot still probes the settings and recovery record.
	# In this build it must not try the job before the user answers.
	require(b.opens == PROBES and not b.answers and not b.seeks)
	require(not b.visits["q5_dispatch_command"] and b.visits["q5_resume_reopen"] == int(prompt))
	require(b"File selected" not in b.uart[0] and b"file.open failed" not in b.uart[0])
	examine(b, 21 if prompt else 1, name, cold=True)
	sectors(b, disk, False)
	return b


def check_targets(b, expected):
	m = b.m
	tool, bed = expected
	require(m.read(m.read(HEATERS)+12) == floating(tool) and m.read(BED+12) == floating(bed))
	require(m.read(0x2000a26c) == floating(tool))


def answer(b, disk, name, job, ok):
	prior = bytes(b.eeprom)
	ready = bool(name) and job and ok
	page = (6 if ready else 21) if ok else 1
	press([b], OK if ok else CANCEL, page)
	examine(b, page, name)
	require(b.answers == ([name] if ok else []))
	require(b.opens == PROBES+([(name, 1)] if ok and name else []))
	require(b.seeks == (SEEKS if ready else []))
	require(b.visits["q5_fat_unlink"] == int(not ok))
	require(not b.visits["q5_dispatch_command"])
	targets = TEMPERATURES if ready else (0, 0)
	check_targets(b, targets)
	b.send(b"M105\n")
	require(b.uart[-1] == b"M105\nok 0\r\nT:0.00 /%d B:0.00 /%d B@:0 @:0\r\n" % targets)
	second(b)
	foreground([b], "one second after recovery response")
	examine(b, page, name)
	check_targets(b, targets)
	require(b.visits["q5_dispatch_command"] == 1)
	require(b.eeprom == (prior if ok else prior[:0x44c]+b"\xa9"+prior[0x44d:]))
	sectors(b, disk, not ok)
	return bytes(b.eeprom), dict(b.disk.blocks)


def scenario(sections, entries, panel, job, saved, ok):
	vol = media()
	name = JOB if saved else b""
	image, disk = source(vol, job, saved)
	with ExitStack() as stack:
		b = boot(stack, sections, entries, panel, vol, image, disk, name, True)
		require(int.from_bytes(b.eeprom[0x46c:0x46e], "little") == TEMPERATURES[0])
		require(b.eeprom[0x46b] == TEMPERATURES[1])
		image, disk = answer(b, disk, name, job, ok)
	if ok:
		# A successful confirmation does not make the next boot automatic.
		# Neither an empty path nor a missing job should prevent cancellation.
		with ExitStack() as stack:
			b = boot(stack, sections, entries, panel, vol, image, disk, name, True)
			require(b.eeprom == image)
			image, disk = answer(b, disk, name, job, False)
	with ExitStack() as stack:
		b = boot(stack, sections, entries, panel, vol, image, disk, name, False)
		foreground([b], "home after Cancel")
		examine(b, 1, name, cold=True)
		require(b.eeprom == image and not b.visits["q5_dispatch_command"])
		sectors(b, disk, False)


def verify(sections, entries):
	panel = ControlPanel(sections, entries)
	for job, saved in ((True, True), (False, True), (True, False)):
		for ok in (False, True):
			scenario(sections, entries, panel, job, saved, ok)
	return dict(prompts=9, confirmations=3, paused=1, retried=2, cancels=6, home_restarts=6,
		seeks=2, temperature_reports=9)
