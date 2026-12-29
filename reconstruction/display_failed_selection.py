"""Verify the RAM selection after serial open failures and a refused Start."""
from contextlib import ExitStack

from machine import require
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import scratch
from sd_board_contract import create
from sd_board_job import ControlPanel
from sd_board_mount import PFT
from sd_board_swap import LENGTH
from sd_command_service import SELECTED
from sd_files import FILE, POSITION
from sd_provider_missing import ERROR
from sd_provider_pending_controls import (DATA, JOB, M24, OTHER, SAVED, boot, cold, media,
	retained, serial, state, timer_calls)
from sd_provider_saved_name import ABSENT, observe
from sd_provider_stale_name import PATH_AT, saved_name, writes


def refused(stack, sections, entries, panel, k, command, path):
	v, image, disk = media(k, pending=False)
	image[PATH_AT:PATH_AT+32] = JOB.ljust(32, b"\0")
	b = boot(stack, sections, entries, panel, v, image, disk)
	m = b.m
	if path == OTHER:
		# This valid older record must block a fresh Start after the open.
		with scratch([b]):
			create([b], PFT, SAVED.ljust(100, b"\0"))
	before = retained(b), dict(b.disk.blocks), b.chip.access.copy()
	serial(b, b"M23 PRINT.GCO\n", b" Size:%d\r\nFile selected\r\n" % len(DATA))
	require(m.string(SELECTED) == JOB and m.read(FILE) == m.read(LOCKS) == VOLUME)
	count, closed = len(b.opens), b.visits["q5_file_close"]
	events = observe(b)
	serial(b, command+b" "+path[3:]+b"\n", ERROR)
	state(b, 1, 0, 0, bytes(6))
	require(b.opens[count:] == [(path, 1)] and not m.read(FILE) and not m.read(LOCKS))
	require(b.visits["q5_file_close"] == closed+1+int(path == OTHER))
	require(not m.read(POSITION) and not events and not b.played and not writes(b))
	require(timer_calls(b) == (0, 0, int(path == OTHER)))
	require((retained(b), b.disk.blocks, b.chip.access) == before)
	saved_name(b, JOB)
	cold(b)
	return b


def verify(sections, entries):
	panel = ControlPanel(sections, entries)
	for k, command, path in ((1000, b"M23", ABSENT), (5000, b"M32", ABSENT), (90000, b"M32", OTHER)):
		with ExitStack() as stack:
			b = refused(stack, sections, entries, panel, k, command, path)
			m = b.m
			require(not m.string(SELECTED) and not m.read(LENGTH))
			serial(b, M24, ERROR)
			require(not m.string(SELECTED) and not m.read(LENGTH) and not m.read(FILE))
			state(b, 1, 0, 0, bytes(6), 0)
			saved_name(b, JOB)
			require(not m.read(LOCKS) and not writes(b) and not b.played)
			cold(b)
			b.check()
	return dict(boots=3, open_failures=2, refused_start=1, rejected_resume=3)
