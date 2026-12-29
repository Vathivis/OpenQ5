"""Confirm heat is delayed until the seek and move scan have both succeeded."""
from contextlib import ExitStack
from struct import pack

from display_leveling import MENU, PAGE
from display_network_linked import object_at
from display_print_test import PRINT
from display_recovery_eof_choice import (CLOCK, FATS, PROBES, check_disk, control, home, medium,
	prompt, reboot, start, touch)
from machine import FLASH, require
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import scratch
from sd_board_job import ControlPanel
from sd_board_resume import DONE, JOB, MOVE
from sd_board_select import CANCEL, OK
from sd_command_service import SELECTED
from sd_files import FILE, POSITION, link
from sd_position import ACTIVE, AXES, OFFSET, RECORD, floating
from sd_reopen import STATUS


ERROR_LINE = b"Error:SD recovery failed\r\n"
PREFIX = b"M114\n"
USABLE = PREFIX+MOVE+b"M105\n"
RESTART = len(PREFIX)


def live_home(b):
	home(b)
	m = b.m
	window = m.read(0x2000c9c8, 2)
	require(m.read(object_at(m, window)+16) == FLASH+0x24f79)
	with scratch([b]):
		require(b.call("window_valid", [window]) == 1)


def failed(sections, entries, panel, clusters, complete):
	image, vol = medium(clusters)
	with ExitStack() as stack:
		b = start(stack, sections, entries, panel, vol, image, vol.blocks)
		b.supply_completion = complete
		prompt(b)
		before = bytes(b.eeprom)
		closes = b.visits["q5_file_close"]
		touch(b, OK)
		require(b.uart[-1] == DONE+ERROR_LINE, b.uart[-1])
		require(b.opens == PROBES+[(JOB, 1)] and b.answers == [JOB])
		require(b.seeks == [(0, 0, 0, 0, 0)] and b.visits["q5_resume_print"] == 1)
		require(b.visits["q5_file_close"] == closes+1 and b.visits["q5_print_time_stop"])
		require(not b.visits["q5_menu_06"] and b.m.cpu.mem_read(PRINT, 6) == CLOCK)
		live_home(b)
		control(b, False, home)
		check_disk(b, before)
	reboot(sections, entries, panel, vol, b)


def paused(b):
	m = b.m
	require(m.read(PAGE, 1) == 6 and m.read(MENU, 2) == 0x0603 and m.read(MENU+50, 1) == 1)
	require(m.read(STATUS, 1) == 4 and not m.read(FILE+ACTIVE, 1))
	require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.read(LOCKS+10, 2) == 1)
	require(m.read(POSITION) == m.read(FILE+OFFSET) == RESTART and m.read(FILE+12) == len(USABLE))
	require(m.read(RECORD, 1) == b.eeprom[0x44c] == 0xa8 and m.string(SELECTED) == JOB)
	require(m.cpu.mem_read(PRINT, 6) == CLOCK and m.cpu.mem_read(AXES, 16) == pack("<4f", 1, 2, 0.5, 1))
	bar = object_at(m, m.read(0x2000c3cc, 2))
	require(m.read(bar+40) == 100*RESTART//len(USABLE))


def restored(b):
	require(b.answers == [JOB] and b.opens == PROBES+[(JOB, 1)])
	require(b.seeks == [(0, 0, 0, 0, 0), (RESTART, RESTART+len(MOVE), RESTART, 0, 1)], b.seeks)
	require(not b.uart[-1] and not b.visits["q5_fat_unlink"])
	returns = [row for row in b.trace if row[0] == "return" and row[1] in ("file_seek", "resume_print")]
	require(returns == [("return", "file_seek", 0, 0), ("return", "file_seek", 0, 1),
		("return", "resume_print", 0, 0)], b.trace)
	last = b.trace.index(returns[-1])
	require(not any(row[0] == "heat" for row in b.trace[:last]), b.trace)
	for name, target in (("tool", 200), ("bed", 65), ("display", 200)):
		require(("heat", name, floating(target)) in b.trace[last+1:], b.trace)
	control(b, True, paused)


def cancelled(b, before):
	vol = b.volume
	require(not b.uart[-1] and not b.answers and not b.seeks and b.opens == PROBES)
	require(not b.visits["q5_resume_print"] and not b.visits["q5_resume_position"])
	require(("return", "fat_unlink", 0, 0) in b.trace and not b.masked)
	require(b.eeprom == before[:0x44c]+b"\xa9"+before[0x44d:] and b.m.cpu.mem_read(PRINT, 6) == CLOCK)
	writes = [vol.root, vol.first, vol.first+vol.width]+([vol.base+1] if vol.fat == 3 else [])
	require([n for write, n, _, _ in b.disk.transfers if write] == writes)
	disk = b.disk.blocks
	root = bytearray(vol.blocks[vol.root])
	root[32] = 0xe5
	fat = bytearray(vol.blocks[vol.first])
	link(fat, vol.fat, 4, 0)
	require({n for n, data in disk.items() if vol.blocks.get(n) != data} == set(writes))
	require(disk[vol.root] == root and disk[vol.first] == disk[vol.first+vol.width] == fat)
	live_home(b)
	control(b, False, home)


def valid(sections, entries, panel, clusters):
	image, vol = medium(clusters, USABLE)
	with ExitStack() as stack:
		b = start(stack, sections, entries, panel, vol, image, vol.blocks)
		prompt(b)
		before = bytes(b.eeprom)
		touch(b, OK)
		restored(b)
		require(before == b.eeprom and b.disk.blocks == vol.blocks)
		require(not any(write for write, _, _, _ in b.disk.transfers))
		image, disk = bytes(b.eeprom), dict(b.disk.blocks)
	with ExitStack() as stack:
		# The same job is available again. Cancel before the second open.
		b = start(stack, sections, entries, panel, vol, image, disk)
		prompt(b)
		require(b.eeprom == image)
		touch(b, CANCEL)
		cancelled(b, image)
	reboot(sections, entries, panel, vol, b)


def verify(sections, entries):
	panel = ControlPanel(sections, entries)
	for clusters in FATS:
		for complete in (False, True):
			failed(sections, entries, panel, clusters, complete)
		valid(sections, entries, panel, clusters)
	return dict(confirmed_eof=6, delayed_heat=3, cold_cancels=3, home_restarts=9,
		sensor_passes=63, reports=21)
