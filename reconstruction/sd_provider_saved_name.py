"""Check the name saved by a fresh serial start and the next accepted recovery scan."""
from collections import Counter
from contextlib import ExitStack

import unicorn as uc
from display_prompts import DIALOG
from machine import require
from sd_blocks import LOCKS, VOLUME
from sd_board_job import ControlPanel
from sd_board_restore import DATA, JOB
from sd_board_resume import FAN
from sd_command_service import SELECTED
from sd_files import FILE
from sd_position import ACTIVE, RECORD
from sd_provider_missing import ERROR
from sd_provider_pending_controls import (CLOCK, FATS, M24, M25, OTHER, PLAYING, boot, cold,
	other, retained, select, serial, state, timer_calls)
from sd_provider_prompt_closed import combined
from sd_provider_stale_name import (NEXT, PATH_AT, check_restart, home, jobs, run_first, saved_name,
	start, writes)
from sd_reopen import STATUS

SLOT = range(PATH_AT, PATH_AT+32)
TRANSFER = Counter((op, at) for op in ("write", "read") for at in SLOT)
ABSENT = b"1:/ABSENT.GCO"


def observe(b):
	# A final comparison alone would also accept a late name write.
	# Observe both assignments without changing either one.
	events = []

	def entering(u, kind, address, width, value, field):
		shift = field-address
		if 0 <= shift < width and (value >> (8*shift)) & 255 == 1:
			events.append((field, bytes(b.eeprom[PATH_AT:PATH_AT+32]),
				bytes(u.mem_read(RECORD+0x28, 32)), writes(b)))

	for field in (STATUS, FILE+ACTIVE):
		b.u.hook_add(uc.UC_HOOK_MEM_WRITE, entering, field, field-3, field)
	return events


def active(name, count):
	slot = name.ljust(32, b"\0")
	return [(field, slot, slot, count) for field in (STATUS, FILE+ACTIVE)]


def changed(before, name):
	image, record = before
	slot = name.ljust(32, b"\0")
	return image[:PATH_AT]+slot+image[PATH_AT+32:], record[:0x28]+slot+record[0x48:]


def resumed(sections, entries, panel, k, direct):
	v, image, disk = jobs(k)
	with ExitStack() as stack:
		b = boot(stack, sections, entries, panel, v, image, disk)
		home(b, disk)
		next_record = changed(retained(b), OTHER)
		access = b.chip.access.copy()
		events = observe(b)
		start(b, direct)
		require(events == active(OTHER, 32), events)
		require(retained(b) == next_record and b.chip.access == access+TRANSFER)
		saved_name(b, OTHER)
		run_first(b, disk)
		blocks = dict(b.disk.blocks)
		serial(b, M25)
		state(b, 6, 2, 0, bytes(6))
		other(b, 9)
		require(retained(b) == next_record and b.chip.access == access+TRANSFER)
		serial(b, M24)
		state(b, 3, 1, 1, PLAYING)
		other(b, 9)
		require(timer_calls(b) == (1, 2, 1) and events == active(OTHER, 32)*2)
		require(b.m.read(FAN, 1) == 41 and b.played == [(b"M106 S41", 9, 9)])
		require(b.disk.blocks == blocks and retained(b) == next_record and b.chip.access == access+TRANSFER)
		b.check()
		eeprom, first = bytes(b.eeprom), len(b.served)
	with ExitStack() as stack:
		n = boot(stack, sections, entries, panel, v, eeprom, blocks)
		check_restart(n, blocks, OTHER, len(NEXT), 9, 27)
		require(not writes(n) and not n.targets)
		return dict(boots=2, via_m32=int(direct), via_m24=int(not direct), restarted=1,
			paused=1, resumed=1, name_bytes=writes(b), readback=32, seeks=len(n.seeks),
			sdio=first+len(n.served))


def unchanged(sections, entries, panel, k, direct):
	v, image, disk = jobs(k)
	with ExitStack() as stack:
		b = boot(stack, sections, entries, panel, v, image, disk)
		home(b, disk)
		before, access = retained(b), b.chip.access.copy()
		blocks = dict(b.disk.blocks)
		events = observe(b)
		select(b)
		require(retained(b) == before and not events and b.chip.access == access)
		require(b.disk.blocks == blocks and not b.played)
		# A failed open must close the idle reader without assigning a
		# different name to a future recovery. Check both request types.
		serial(b, b"M32 ABSENT.GCO\n" if direct else b"M23 ABSENT.GCO\n", ERROR)
		state(b, 1, 0, 0, CLOCK)
		require(not b.m.read(FILE) and not b.m.read(LOCKS) and b.opens[-1] == (ABSENT, 1))
		require(retained(b) == before and not events and b.chip.access == access)
		if direct:
			serial(b, b"M32 PRINT.GCO\n")
		else:
			serial(b, b"M23 PRINT.GCO\n", b" Size:1108\r\nFile selected\r\n")
			require(retained(b) == before and not events and b.chip.access == access)
			serial(b, M24)
		state(b, 1 if direct else 3, 1, 1, PLAYING)
		require(b.m.string(SELECTED) == JOB and b.m.read(FILE+12) == len(DATA))
		require(b.m.read(FILE) == b.m.read(LOCKS) == VOLUME and b.opens[-1] == (JOB, 1))
		require(events == active(JOB, 0) and b.chip.access == access and retained(b) == before)
		require(b.disk.blocks == blocks and not b.played)
		saved_name(b, JOB)
		cold(b)
		b.check()
		return dict(boots=1, failed_opens=1, unchanged_starts=1, sdio=len(b.served))


def select_only(sections, entries, panel, k):
	v, image, disk = jobs(k)
	with ExitStack() as stack:
		b = boot(stack, sections, entries, panel, v, image, disk)
		home(b, disk)
		before, blocks = retained(b), dict(b.disk.blocks)
		select(b)
		require(retained(b) == before and not writes(b) and b.disk.blocks == blocks)
		saved_name(b, JOB)
		state(b, 1, 0, 0, CLOCK)
		first = len(b.served)
	with ExitStack() as stack:
		n = boot(stack, sections, entries, panel, v, before[0], blocks)
		require(n.m.read(RECORD, 1) == 0xa9 and not n.m.read(DIALOG, 1))
		require(not n.m.read(FILE) and not n.m.read(LOCKS) and not n.played and not n.answers)
		require(n.disk.blocks == blocks and n.eeprom == before[0] and not writes(n))
		state(n, 1, 0, 0, bytes(6))
		saved_name(n, JOB)
		cold(n)
		return dict(boots=2, selection_only=1, sdio=first+len(n.served))


def exercise(sections, entries):
	total = Counter()
	panel = ControlPanel(sections, entries)
	for k in FATS:
		for direct in (False, True):
			total.update(resumed(sections, entries, panel, k, direct))
			total.update(unchanged(sections, entries, panel, k, direct))
		total.update(select_only(sections, entries, panel, k))
	return dict(total)


def verify(archive, owners):
	return exercise(*combined(archive, owners, protect_recovery_media=True, reject_diagnostics=True))
