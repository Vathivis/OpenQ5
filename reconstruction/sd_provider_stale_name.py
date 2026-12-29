"""Preserve the stale job name after Cancel and a new serial job with the earlier OpenQ5 policy."""
from collections import Counter
from contextlib import ExitStack
from struct import unpack_from

from display_prompts import DIALOG
from machine import require
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import press
from sd_board_complete import foreground
from sd_board_job import ControlPanel
from sd_board_mount import PFT
from sd_board_restore import DATA, JOB
from sd_board_resume import FAN
from sd_board_select import CANCEL, OK
from sd_board_swap import LENGTH
from sd_command_service import SELECTED
from sd_files import FILE, POSITION
from sd_position import OFFSET, RECORD
from sd_provider_hold_recovery import cancelled
from sd_provider_pending_controls import (CLOCK, FATS, M24, OTHER, PLAYING, WRITTEN, boot, cold,
	media, other, prompt, retained, select, serial, state)
from sd_provider_prompt_closed import combined

PATH_AT = 0x474
NEXT = b"M106 S41\nG1 X3 Y4 E5 F1200\nM114\n"


def jobs(k):
	v, image, disk = media(k)
	# Give the second job a valid recovery move too. Its move starts
	# at byte 9 and ends at 27. The old file matches at 0 through 20.
	require(len(NEXT) == unpack_from("<I", disk[v.root], 96+28)[0] == 32)
	disk[v.data+7*v.size] = NEXT.ljust(512, b"\0")
	return v, image, disk


def saved_name(b, name):
	wanted = name.ljust(32, b"\0")
	require(len(name) < 32 and b.eeprom[PATH_AT:PATH_AT+32] == wanted)
	require(bytes(b.u.mem_read(RECORD+0x28, 32)) == wanted)


def writes(b):
	return sum(n for (op, at), n in b.chip.access.items() if op == "write" and PATH_AT <= at < PATH_AT+32)


def home(b, disk):
	prompt(b, disk)
	before, free = retained(b), b.m.read(VOLUME+16)
	press([b], CANCEL, 1)
	cancelled(b, before, disk, free)
	require(not b.commands and not writes(b))
	saved_name(b, JOB)


def start(b, direct):
	if direct:
		serial(b, b"M32 SECOND.GCO\n")
		require(b.commands == [(32, OTHER[3:])])
	else:
		select(b)
		state(b, 1, 0, 0, CLOCK)
		require(not writes(b))
		saved_name(b, JOB)
		serial(b, M24)
		require(b.commands == [(23, OTHER), (24, None)])
	other(b, 0)
	state(b, 1 if direct else 3, 1, 1, PLAYING)
	require(not b.played and b.opens[-1] == (OTHER, 1))


def file_record(b, original):
	v, disk = b.volume, b.disk.blocks
	root = disk[v.root]
	require(root[32:43] == b"MKS_PFT SYS" and unpack_from("<I", root, 60)[0] == 100)
	require(root[:32] == original[v.root][:32] and root[64:] == original[v.root][64:])
	cluster = unpack_from("<H", root, 58)[0] | unpack_from("<H", root, 52)[0] << 16
	require(cluster not in (0, 1, 4, 5, 8, 9))
	sector = v.data+(cluster-2)*v.size
	require(disk[sector] == WRITTEN.ljust(512, b"\0"))
	require(disk[v.data+2*v.size] == original[v.data+2*v.size])
	require(disk[v.first] == disk[v.first+v.width])
	allowed = {v.root, v.first, v.first+v.width, sector}
	if v.fat == 3:
		allowed.add(v.base+1)
	require(all(n in allowed for w, n, _, _ in b.disk.transfers if w))
	require(all(disk[n] == value for n, value in original.items() if n not in allowed))
	require([n for w, n, _, _ in b.disk.transfers if w].count(sector) == 1)
	return cluster


def run_first(b, disk):
	foreground([b], "new job before reset")
	other(b, 9)
	require(b.m.read(FAN, 1) == 41 and b.played == [(b"M106 S41", 9, 9)])
	require(b.opens[-1] == (PFT, 18))
	return file_record(b, disk)


def check_restart(b, disk, name, size, offset, end):
	m = b.m
	state(b, 21, 0, 0, bytes(6))
	saved_name(b, name)
	require(m.read(DIALOG, 1) == 2 and m.string(SELECTED) == name)
	require(m.read(RECORD, 1) == b.eeprom[0x44c] == 0xa8 and not m.read(RECORD+0x24))
	require(not m.read(FILE) and not m.read(LOCKS) and not b.answers and not b.seeks)
	require(not b.played and not m.read(FAN, 1) and b.opens[-1] == (PFT, 1))
	cold(b)
	count = len(b.opens)
	press([b], OK, 6)
	state(b, 6, 4, 0, bytes(6))
	require(b.answers == [name] and b.opens[count:] == [(name, 1)])
	require(b.seeks == [(0, 0, 0, 0, 0), (offset, end, offset, 0, 1)])
	require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.read(LOCKS+10, 2) == 1)
	require(m.read(FILE+12) == m.read(LENGTH) == size)
	require(m.read(FILE+OFFSET) == m.read(POSITION) == offset)
	require(m.string(SELECTED) == name and not b.played and not b.commands and not m.read(FAN, 1))
	require(b.disk.blocks == disk and not any(w for w, _, _, _ in b.disk.transfers))
	saved_name(b, name)
	cold(b)
	b.check()


def control(sections, entries, panel, k, direct):
	v, image, disk = jobs(k)
	with ExitStack() as stack:
		b = boot(stack, sections, entries, panel, v, image, disk)
		home(b, disk)
		before = retained(b)
		start(b, direct)
		require(retained(b) == before)
		cluster = run_first(b, disk)
		require(retained(b) == before and not writes(b))
		saved_name(b, JOB)
		b.check()
		eeprom, blocks, first = bytes(b.eeprom), dict(b.disk.blocks), len(b.served)
	with ExitStack() as stack:
		n = boot(stack, sections, entries, panel, v, eeprom, blocks)
		check_restart(n, blocks, JOB, len(DATA), 0, 20)
		require(not writes(n))
		return dict(boots=2, cancelled=1, selected=int(not direct), direct=int(direct), stale=1,
			opened_previous=1, sdio=first+len(n.served), reallocated=int(cluster != 4))


def exercise(sections, entries):
	total = Counter()
	panel = ControlPanel(sections, entries)
	for k in FATS:
		for direct in (False, True):
			total.update(control(sections, entries, panel, k, direct))
	return dict(total)


def verify(archive, owners):
	return exercise(*combined(archive, owners))
