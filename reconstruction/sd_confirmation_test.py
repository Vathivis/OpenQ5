# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Verify the file confirmation guard using the ordinary protected service link."""
from collections import Counter
from contextlib import ExitStack
from struct import pack
import sys

import build
from card_job_test import ControlPanel, Services
from cold_start import GUARDS, PROFILE, outputs_off, report
from display_leveling import PAGE
from display_panel_linked import HOME_KEYS, HOME_SMALL, TOOL_KEYS, test_flash
from display_print_test import PRINT
from display_prompts import DIALOG
from display_targets_board import caption
from machine import FLASH, REGS, require
from profile_provider_test import PATH, card
from sd_blocks import LOCKS, VOLUME, VOLUMES
from sd_board_browser import ICONS, STAGES, press
from sd_board_complete import foreground
from sd_board_mount import NAMES as PROBES, Volume
from sd_board_resume import DONE, JOB
from sd_board_select import CANCEL, OK, PRINT_KEYS
from sd_board_touch import PAUSED, RUNNING
from sd_browser_page import NAMES, ROWS
from sd_browser_start import COUNT, CURSOR, PATH as FOLDER
from sd_command_service import CARD_COMMAND, SELECTED
from sd_files import FILE, POSITION
from sd_independent import Independent, opened
from sd_main_loop import WRITING
from sd_position import ACTIVE, MOUNTED, OFFSET, RECORD
from sd_record_service import MAIN_RECORD, record
from sd_reopen import STATUS
from sd_scan import LINE
from sd_selection_cases import OTHER
import storage_replies as service

HOME_FILES, ROW = (270, 125), (22, 70)
# Inside dialog OK, in the gap between the first two buttons on Home.
CHOOSE = (79, 142)
FAILED = b"Error:SD request failed\r\n"
DISCARDED = b"Error:SD recording failed\r\n"
TEMP = b"T:0.00 /0 B:0.00 /0 B@:0 @:0\r\n"
COORDS = b"X:0.00 Y:0.00 Z:0.000 E:0.0000\r\n"
LIST = b"Begin file list\r\nQ5.CFG\r\nrobin_nano_config.txt\r\nPRINT.GCO\r\nSECOND.GCO\r\nEnd file list\r\n"
HELD = (b"M21\n", b"M23 SECOND.GCO\n", b"M24\n", b"M25\n", b"M30 PRINT.GCO\n", b"M32 SECOND.GCO\n")


class Prompt(Services):
	def connect(self, *args):
		super().connect(*args)
		self.records = []

	def stop(self, u, pc, width, stage):
		site = u.reg_read(REGS[0])
		if site in STAGES:
			require(service.request(self.m, False) == site)
			self.scans.append(site)
		elif site == MAIN_RECORD:
			self.records.append((record(self.m, site, False, pc), self.m.string(LINE)))
		else:
			super().stop(u, pc, width, stage)
			if site == CARD_COMMAND and self.commands[-1] == (22, None) and not self.dialogs:
				# Inspect M22 before the C service can unregister the volume.
				m = self.m
				require(m.read(FILE+MOUNTED, 1) and m.read(VOLUMES+4) == VOLUME)
				require(m.read(PAGE, 1) == 1 and not m.string(SELECTED) and not m.string(FOLDER))
				require(not m.read(CURSOR) and not m.read(COUNT) and not m.read(ROWS, 1))
				require(u.mem_read(NAMES, ROWS-NAMES) == bytes(ROWS-NAMES))


def media(sections, entries, k, changed=False):
	fs, _ = card(Independent(sections, entries), k, 2, PROFILE)
	data = (b"M105\n", b"M114\n")
	for name, line in zip((JOB, OTHER), data[::-1] if changed else data):
		require(fs.call(opened, name, 7) == 0)
		fs.write(line)
		fs.close()
	v = Volume(k, 1, 0)
	v.blocks = dict(fs.disks[0].blocks)
	return v


def files(b):
	press([b], HOME_FILES, 2)
	require(b.m.read(ROWS, 1) == 2 and b.scans[-5:] == [service.PAGE]*5)
	require((b.m.string(NAMES), b.m.string(NAMES+200)) == (JOB, OTHER))


def idle(b, page, writing=0):
	m = b.m
	require(m.read(PAGE, 1) == page and not m.read(FILE) and not m.read(LOCKS))
	require(not m.read(FILE+ACTIVE, 1) and not m.read(STATUS, 1) and not m.read(PRINT+5, 1))
	require(m.read(WRITING, 1) == writing and len(b.opens) == 5 and not b.dialogs)
	require(b.eeprom[0x474:0x494] == b.u.mem_read(RECORD+40, 32) == bytes(32))
	if page == 21:
		require(m.read(DIALOG, 1) == 1 and caption(m, DIALOG+10) == JOB[3:])
		require(m.string(SELECTED) == JOB and m.read(FILE+MOUNTED, 1))
	outputs_off(b)


def hold(b):
	report(b, b"M20\n", LIST)
	report(b, b"M27\n", b"Not SD printing\r\n")
	idle(b, 21)
	before = len(b.disk.transfers)
	for line in HELD:
		report(b, line, FAILED)
		idle(b, 21)
	report(b, b"M28 PRINT.GCO\n", FAILED)
	idle(b, 21, 2)
	dispatched = b.visits["q5_dispatch_command"]
	report(b, b"M114\n", DISCARDED)
	foreground([b], "delayed end")
	idle(b, 21, 2)
	report(b, b"M29\n", DISCARDED)
	idle(b, 21)
	require(b.records == [(0, b"M114"), (1, b"M29")])
	require(b.visits["q5_dispatch_command"] == dispatched and len(b.disk.transfers) == before)
	require(b.commands == [(20, b"1:"), (27, None)] and b.disk.blocks == b.volume.blocks)


def exchange(b, v):
	report(b, b"M22\n", b"")
	idle(b, 1)
	m = b.m
	require(not m.read(FILE+MOUNTED, 1) and not m.read(VOLUMES+4))
	require(not m.read(ROWS, 1) and not m.string(SELECTED) and b.disk.blocks == b.volume.blocks)
	b.volume, b.disk.blocks = v, dict(v.blocks)
	report(b, b"M21\n", b"")
	require(m.read(FILE+MOUNTED, 1) and m.read(VOLUMES+4) == VOLUME)
	press([b], CHOOSE, 1)
	idle(b, 1)
	require(b.commands == [(22, None), (21, None)] and len(b.scans) == 5)
	files(b)
	press([b], ROW, 21)
	idle(b, 21)


def confirm(b, expected):
	press([b], CHOOSE, 3)
	m = b.m
	require(b.dialogs == [(service.SELECT, JOB), (service.START, JOB)] and b.opens[5:] == [(JOB, 1)])
	require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.string(SELECTED) == JOB)
	require(m.read(FILE+ACTIVE, 1) == m.read(STATUS, 1) == m.read(PRINT+5, 1) == 1)
	require(b.eeprom[0x474:0x494] == b.u.mem_read(RECORD+40, 32) == JOB.ljust(32, b"\0"))
	foreground([b], "confirmed")
	require(b.uart[-1] == expected and m.read(POSITION) == m.read(FILE+OFFSET) == 5)
	foreground([b], "completed")
	require(b.uart[-1] == DONE and not m.read(FILE+ACTIVE, 1) and not m.read(STATUS, 1))
	report(b, b"M22\n", b"")
	require(not m.read(FILE) and not m.read(LOCKS) and not m.read(PRINT+5, 1))


def exercise(sections, entries):
	total = Counter()
	panel = ControlPanel(sections, entries)
	for k in (1000, 5000, 90000):
		v = media(sections, entries, k)
		new = media(sections, entries, k, True)
		require(v.blocks[v.root] == new.blocks[new.root])
		require(sum(v.blocks[n] != new.blocks[n] for n in v.blocks) == 2)
		for case in ("hold", "list", "dialog"):
			with ExitStack() as stack:
				b = Prompt(sections, entries, bytes(2048), True)
				b.connect(stack, panel, v, dict(v.blocks), False)
				b.start(0x55)
				b.check()
				require(b.opens == [(n, 1) for n in (PATH, *PROBES)])
				foreground([b], "Home")
				files(b)
				if case != "list":
					press([b], ROW, 21)
					idle(b, 21)
				if case == "hold":
					hold(b)
				else:
					exchange(b, new)
				confirm(b, TEMP if case == "hold" else COORDS)
				require(not b.masked and not b.calls and b.disk.blocks == b.volume.blocks)
				require(not any(w for w, _, _, _ in b.disk.transfers))
				total.update(boots=1, **{case: 1}, scans=len(b.scans), records=len(b.records),
					sdio=len(b.disk.transfers), refused=(len(HELD)+1)*int(case == "hold"))
	return dict(total)


def previous_reader(sections, entries):
	# A second physical touch at the old OK location is now a Home
	# button. Give the panel its Tools images as well as the card icons.
	panel = ControlPanel(sections, entries)
	icons = [(name, 32, 35) for name in HOME_SMALL]
	keys = HOME_KEYS+ICONS+PRINT_KEYS+PAUSED+RUNNING+TOOL_KEYS+(0x49b2c,)
	icons.extend((name, 78, 104) for name in keys)
	panel.files = test_flash(panel.extra, icons, 0)
	panel.files.update({0: pack("<I", 0xaa558761), 0x600000: bytes(4)})
	for k in (1000, 5000, 90000):
		v = media(sections, entries, k)
		with ExitStack() as stack:
			b = Prompt(sections, entries, bytes(2048), True)
			m = b.m
			b.connect(stack, panel, v, dict(v.blocks), False)
			b.start(0x55)
			foreground([b], "Home")
			files(b)
			report(b, b"M23 SECOND.GCO\n", b" Size:5\r\nFile selected\r\n")
			require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.string(SELECTED) == OTHER)
			press([b], ROW, 21)
			require(not m.read(FILE) and not m.read(LOCKS) and m.string(SELECTED) == JOB)
			require(caption(m, DIALOG+10) == JOB[3:])
			press([b], CANCEL, 2)
			require(not m.string(SELECTED))
			report(b, b"M24\n", FAILED)
			report(b, b"M25\n", FAILED)
			require(m.read(PAGE, 1) == 2 and m.read(FILE+MOUNTED, 1))
			require(not m.read(FILE) and not m.read(LOCKS) and not m.read(STATUS, 1))
			press([b], ROW, 21)
			report(b, b"M22\n", b"")
			report(b, b"M21\n", b"")
			press([b], OK, 31)
			require(not b.dialogs and not m.read(FILE+ACTIVE, 1) and not m.read(PRINT+5, 1))
			require(not m.read(FILE) and not m.read(LOCKS) and not m.string(SELECTED))
			require(b.disk.blocks == v.blocks and not any(w for w, _, _, _ in b.disk.transfers))
			outputs_off(b)
			b.check()
	return dict(boots=3, released=3, canceled=3, tools=3)


def verify(archive, owners):
	sections, entries, imports = build.link_test(archive, owners, application=True,
		provider=build.SERVICE_MAIN, **GUARDS, panel_temperatures=True, guard_selection=True)
	require(not imports and entries.keys() == owners.keys())
	return exercise(sections, entries), previous_reader(sections, entries)


if __name__ == "__main__":
	build.OUT = build.OUT/"selection"
	print(sys.version, sys.executable, flush=True)
	print("PASS file confirmation", verify(*build.compile_sources()), flush=True)
