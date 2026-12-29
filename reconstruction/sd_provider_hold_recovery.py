"""Reject serial selection, start and pause before a recovery prompt is answered."""
from collections import Counter
from contextlib import ExitStack
from struct import pack_into

from display_leveling import PAGE
from display_prompts import DIALOG
from machine import require
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import press
from sd_board_complete import foreground
from sd_board_job import ControlPanel
from sd_board_restore import JOB, MOVE, RESTART, SAVED_AT, progress
from sd_board_resume import FAN
from sd_board_select import CANCEL, OK
from sd_command_service import SELECTED
from sd_files import FILE, link
from sd_position import BED, HEATERS, RECORD, floating
from sd_provider_missing import ERROR
from sd_provider_pending_controls import (CASES, CLOCK, FATS, M23, M24, M25, boot, checked, cold,
	media, ordinary, prompt, retained, serial, state, timer_calls)


def untouched(b):
	# A stale handle can be invisible in the open flag. Compare the
	# complete file object, volume, name buffers and both lock entries.
	m = b.m
	return (bytes(b.u.mem_read(FILE, 0x46f)), bytes(b.u.mem_read(LOCKS, 24)),
		bytes(b.u.mem_read(SELECTED, 150)), bytes(b.u.mem_read(FILE+0x49c, 100)),
		retained(b), m.read(DIALOG+4, 2), timer_calls(b), len(b.opens),
		len(b.commands), len(b.disk.transfers))


def decline(b, disk, sequence, mounted=1):
	window = prompt(b, disk, mounted)
	before = untouched(b)
	for cmd in sequence:
		serial(b, cmd, ERROR)
		require(prompt(b, disk, mounted) == window and untouched(b) == before)
	foreground([b], "one pass with the prompt still up")
	require(not b.uart[-1] and prompt(b, disk, mounted) == window and untouched(b) == before)


def restored(b, before, disk):
	m = b.m
	state(b, 6, 4, 0, CLOCK)
	progress([b], 0, 0)
	require(b.answers == [JOB] and b.opens[-1] == (JOB, 1) and m.string(SELECTED) == JOB)
	require(b.seeks == [(SAVED_AT, 0, SAVED_AT, 0, 0), (RESTART, RESTART+len(MOVE), RESTART, 0, 1)])
	require(retained(b) == before and b.disk.blocks == disk and not b.played)
	require(not any(w for w, _, _, _ in b.disk.transfers) and not b.uart[-1])
	require(m.read(FAN, 1) == 84 and m.read(m.read(HEATERS)+12) == floating(200))
	require(m.read(BED+12) == floating(65) and b.targets)


def cancelled(b, before, disk, free):
	m, v = b.m, b.volume
	state(b, 1, 0, 0, CLOCK)
	cold(b)
	require(not m.read(FILE) and not m.read(LOCKS) and not m.read(FAN, 1))
	require(not b.answers and not b.seeks and not b.played and not b.uart[-1])
	require(m.read(RECORD, 1) == 0xa9 and m.string(SELECTED) == JOB)
	image, record = before
	require(b.eeprom == image[:0x44c]+b"\xa9"+image[0x44d:])
	require(bytes(b.u.mem_read(RECORD+1, 72)) == record[1:])
	expected = dict(disk)
	root = bytearray(disk[v.root])
	root[32] = 0xe5
	expected[v.root] = bytes(root)
	fat = bytearray(disk[v.first])
	link(fat, v.fat, 4, 0)
	expected[v.first] = expected[v.first+v.width] = bytes(fat)
	writes = [v.root, v.first, v.first+v.width]
	if v.fat == 3:
		info = bytearray(disk[v.base+1])
		pack_into("<I", info, 488, free+1)
		expected[v.base+1] = bytes(info)
		writes.append(v.base+1)
	require([n for w, n, _, _ in b.disk.transfers if w] == writes)
	require(b.disk.blocks == expected, [n for n in expected if b.disk.blocks.get(n) != expected[n]])


def guarded(sections, entries, panel, k, sequence, ok, reinsert=False):
	v, image, disk = media(k)
	with ExitStack() as stack:
		b = boot(stack, sections, entries, panel, v, image, disk)
		before = retained(b)
		require(not b.commands and timer_calls(b) == (0, 0, 0))
		decline(b, disk, sequence)
		require(not b.commands)
		if reinsert:
			serial(b, b"M22\n")
			decline(b, disk, sequence, mounted=0)
			serial(b, b"M21\n")
			require(b.commands == [(22, None), (21, None)] and retained(b) == before)
			prompt(b, disk)
		free = b.m.read(VOLUME+16)
		press([b], OK if ok else CANCEL, 6 if ok else 1)
		for step in range(2):
			if step:
				foreground([b], "unchanged after the touch")
			if ok:
				restored(b, before, disk)
			else:
				cancelled(b, before, disk, free)
		next_image, next_disk, first = bytes(b.eeprom), dict(b.disk.blocks), len(b.served)
	with ExitStack() as stack:
		n = boot(stack, sections, entries, panel, v, next_image, next_disk)
		require(n.disk.blocks == next_disk and n.eeprom == next_image)
		require(not n.commands and not n.played and not n.seeks and not n.answers)
		if ok:
			prompt(n, next_disk)
		else:
			require(n.m.read(PAGE, 1) == 1 and n.m.read(RECORD, 1) == 0xa9)
			require(not n.m.read(FILE) and not n.m.read(LOCKS) and not n.m.read(DIALOG, 1))
			cold(n)
		n.check()
		return dict(boots=2, prompts=1, declined=len(sequence)*(1+int(reinsert)), accepted=int(ok),
			cancelled=int(not ok), reinsert=int(reinsert), sdio=first+len(n.served))


def exercise(sections, entries):
	total = Counter()
	panel = ControlPanel(sections, entries)
	for k in FATS:
		for sequence in CASES:
			for ok in (True, False):
				total.update(guarded(sections, entries, panel, k, sequence, ok))
		total.update(guarded(sections, entries, panel, k, (M23, M24, M25), True, reinsert=True))
		total.update(ordinary(sections, entries, panel, k))
	return dict(total)


def verify(archive, owners):
	return exercise(*checked(archive, owners, hold=True))
