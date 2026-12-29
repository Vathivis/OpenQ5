"""Allow ordinary card commands after an actual OK or Cancel ends dialog 2."""
from collections import Counter
from contextlib import ExitStack

import build
from display_prompts import DIALOG
from machine import require
from sd_blocks import LOCKS, VOLUME, VOLUMES
from sd_board_browser import press
from sd_board_complete import foreground
from sd_board_job import ControlPanel
from sd_board_restore import JOB, MOVE, RESTART, progress
from sd_board_resume import FAN
from sd_board_select import CANCEL, OK
from sd_command_service import SELECTED
from sd_files import FILE
from sd_provider_hold_recovery import cancelled, decline, restored
from sd_provider_pending_controls import (CLOCK, FATS, M23, M24, M25, OTHER, PLAYING, boot, media,
	other, retained, select, serial, state, timer_calls)


def combined(archive, owners, **options):
	sections, entries, imports = build.link_test(archive, owners, application=True,
		provider=build.SERVICE_MAIN, confirm_recovery=True, check_recovery=True,
		hold_recovery=True, check_sensors=True, panel_identifier=True, **options)
	require(not imports and entries.keys() == owners.keys())
	return sections, entries


def after_cancel(b):
	m = b.m
	select(b)
	state(b, 1, 0, 0, CLOCK)
	serial(b, M24)
	state(b, 3, 1, 1, PLAYING)
	foreground([b], "new job")
	other(b, 9)
	require(m.read(FAN, 1) == 41)
	serial(b, M25)
	state(b, 6, 2, 0, bytes(6))
	foreground([b], "pause new job")
	other(b, 9)
	require(m.read(FAN, 1) == 41 and not b.uart[-1])
	serial(b, M24)
	state(b, 3, 1, 1, PLAYING)
	foreground([b], "resume new job")
	other(b, 18)
	require(m.read(FAN, 1) == 45)
	serial(b, b"M22\n")
	require(not m.read(VOLUMES+4) and not m.read(FILE) and not m.read(LOCKS))
	serial(b, b"M21\n")
	serial(b, b"M32 SECOND.GCO\n")
	state(b, 3, 1, 1, PLAYING)
	other(b, 0)
	foreground([b], "run first line again")
	other(b, 9)
	require(m.read(FAN, 1) == 41)
	serial(b, b"M22\n")
	require(not m.read(FILE) and not m.read(LOCKS) and not m.read(VOLUMES+4))
	require(b.commands == [(23, OTHER), (24, None), (25, None), (24, None),
		(22, None), (21, None), (32, OTHER[3:]), (22, None)])
	require(b.played == [(b"M106 S41", 9, 9), (b"M106 S45", 18, 18), (b"M106 S41", 9, 9)])
	require(timer_calls(b) == (2, 3, 3))


def after_ok(b):
	m = b.m
	serial(b, M24)
	state(b, 3, 1, 1, PLAYING)
	progress([b], 0, 1)
	# Pause before the first file read. The recovered job has status 4,
	# so the first M24 uses a timer reset. From status 2 it just resumes.
	serial(b, M25)
	state(b, 6, 2, 0, bytes(6))
	foreground([b], "pause recovered job")
	progress([b], 0, 0)
	require(not b.played and not b.uart[-1] and m.read(FAN, 1) == 84)
	serial(b, M24)
	state(b, 3, 1, 1, PLAYING)
	foreground([b], "resume recovered job")
	progress([b], 1, 1)
	end = RESTART+len(MOVE)
	require(b.played == [(MOVE.rstrip(), end, end)])
	require(b.commands == [(24, None), (25, None), (24, None)])
	require(m.string(SELECTED) == JOB and b.answers == [JOB] and timer_calls(b) == (1, 2, 1))


def answered(sections, entries, panel, k, ok):
	v, image, disk = media(k)
	with ExitStack() as stack:
		b = boot(stack, sections, entries, panel, v, image, disk)
		before, free = retained(b), b.m.read(VOLUME+16)
		decline(b, disk, (M23, M24, M25))
		press([b], OK if ok else CANCEL, 6 if ok else 1)
		# The dialog byte outlives its window. Test both sides of the
		# page transition with the same board and the same serial path.
		require(b.m.read(DIALOG, 1) == 2 and not b.commands)
		if ok:
			restored(b, before, disk)
			after_ok(b)
		else:
			cancelled(b, before, disk, free)
			after_cancel(b)
		require(b.m.read(DIALOG, 1) == 2)
		b.check()
		return dict(boots=1, declined=3, restored=int(ok), cancelled=int(not ok),
			commands=len(b.commands), lines=len(b.played), sdio=len(b.served))


def exercise(sections, entries):
	total = Counter()
	panel = ControlPanel(sections, entries)
	for k in FATS:
		for ok in (False, True):
			total.update(answered(sections, entries, panel, k, ok))
	return dict(total)


def verify(archive, owners):
	return exercise(*combined(archive, owners))
