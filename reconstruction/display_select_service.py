"""Check both serial selectors and dialog 1 and 2 on the protected C service link."""
from contextlib import ExitStack
from struct import pack

from display_dispatch_test import FLAGS
from display_leveling import PAGE
from display_print_test import PRINT
from display_prompts import DIALOG
from machine import require
from reports import output
from sd_blocks import LOCKS
from sd_board_browser import BUFFER, SOURCE, call, press, scratch
from sd_board_complete import foreground
from sd_board_job import ControlPanel
from sd_command_service import SELECTED
from sd_confirmation_test import CHOOSE, FAILED, ROW, TEMP, Prompt, confirm, files, media as files_card
from sd_files import FILE
from sd_position import ACTIVE
from sd_provider_pending_controls import (CLOCK, JOB, OTHER, PLAYING, boot, clock, cold, media,
	other, prompt, retained, select, serial, state, timer_calls)
from sd_provider_stale_name import saved_name
from storage_replies import SELECT


def readers(b, disk):
	m = b.m
	select(b)
	serial(b, b"M32 ABSENT.GCO\n", FAILED)
	require(not m.read(FILE) and not m.read(LOCKS) and timer_calls(b) == (0, 0, 0))
	serial(b, b"M32 SECOND.GCO\n")
	state(b, 1, 1, 1, PLAYING)
	saved_name(b, OTHER)
	first = len(b.opens)
	for command in (b"M32 SECOND.GCO\n", b"M32 PRINT.GCO\n", b"M23 PRINT.GCO\n"):
		serial(b, command, FAILED)
		other(b, 0)
		require(len(b.opens) == first and timer_calls(b) == (1, 1, 0))
	foreground([b], "original reader after refusal")
	require(b.played == [(b"M106 S41", 9, 9)])
	serial(b, b"M25\n")
	serial(b, b"M32 PRINT.GCO\n", FAILED)
	other(b, 9)
	state(b, 6, 2, 0, bytes(6))
	serial(b, b"M24\n")
	foreground([b], "original reader resumed")
	require(b.played[-1] == (b"M106 S45", 18, 18))
	serial(b, b"M22\n")
	serial(b, b"M21\n")
	select(b)
	# Two standalone dispatch frames with STOP already posted, before
	# the next poll. Leave the bit and the selected reader in place.
	before = bytes(b.u.mem_read(FILE, 0x228)), len(b.opens), timer_calls(b)
	with scratch([b]):
		m.write(FLAGS, 4, 1)
		for code in (23, 32):
			m.write(BUFFER, pack("<4H", 0x8002, 0, 0, code)+bytes(76)+pack("<I", SOURCE)+bytes(4))
			m.write(SOURCE, JOB[3:]+b"\0")
			m.events.clear()
			b.call("dispatch_m", (BUFFER,))
			require(output(m) == FAILED and m.read(FLAGS, 1) == 4)
			require(before == (bytes(b.u.mem_read(FILE, 0x228)), len(b.opens), timer_calls(b)))
			other(b, 0)
	require(b.disk.blocks == disk)
	b.check()


def recovery(b, disk):
	# A fatal error is present on entry to this independent dialog frame.
	# There is no separate Start call on the recovery route.
	m = b.m
	window = prompt(b, disk)
	before = retained(b), len(b.opens), len(b.disk.transfers)
	with scratch([b]):
		m.write(SOURCE, b"Stopped\0")
		m.write(0x200024b8, SOURCE)
		m.write(BUFFER, pack("<IHHI", 0x26, window, m.read(DIALOG+12, 2), 2))
		require(b.call("dialog_event", (BUFFER,)) == 0)
		require(m.read(0x200024b8) == SOURCE and b.answers == [JOB])
		require(before == (retained(b), len(b.opens), len(b.disk.transfers)))
		require(m.read(DIALOG, 1) == 2 and m.read(PAGE, 1) == 21 and clock(b) == CLOCK)
		require(not m.read(FILE) and not m.read(LOCKS) and not b.seeks and not b.masked)
		require(b.disk.blocks == disk and m.string(SELECTED) == JOB)
		cold(b)
	b.check()


def fresh(stack, sections, entries, panel, missing):
	v = files_card(sections, entries, 5000)
	b = Prompt(sections, entries, bytes(2048), True)
	b.connect(stack, panel, v, dict(v.blocks), False)
	b.start(0x55)
	foreground([b], "Home")
	files(b)
	press([b], ROW, 21)
	if not missing:
		confirm(b, TEMP)
	else:
		with scratch([b]):
			call([b], 0, "fat_unlink", SELECTED)
		press([b], CHOOSE, 1)
		require(b.dialogs == [(SELECT, JOB)] and b.opens[-1] == (JOB, 1))
		m = b.m
		require(not m.read(FILE) and not m.read(LOCKS) and not m.read(PRINT+5, 1))
		require(not m.read(FILE+ACTIVE, 1))
	b.check()


def verify(sections, entries):
	panel = ControlPanel(sections, entries)
	for test, k in ((readers, 1000), (recovery, 90000)):
		v, image, disk = media(k, pending=test is recovery)
		with ExitStack() as stack:
			test(boot(stack, sections, entries, panel, v, image, disk), disk)
	for missing in (False, True):
		with ExitStack() as stack:
			fresh(stack, sections, entries, panel, missing)
	return dict(boots=4, posted_refusals=3, confirmations=2)
