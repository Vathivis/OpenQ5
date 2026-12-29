# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Verify the list folder, actual button labels and reader identity across serial M23."""
from collections import Counter
from contextlib import ExitStack
import sys

import build
from card_job_test import Services, ControlPanel
from cold_start import GUARDS, PROFILE, outputs_off, report
from display_leveling import PAGE
from display_network_linked import object_at
from display_print_test import PRINT
from display_prompts import DIALOG
from display_targets_board import caption
from machine import REGS, require
from profile_provider_test import card
from sd_blocks import LOCKS, VOLUME, VOLUMES
from sd_board_browser import ROOT, STAGES, press
from sd_board_complete import foreground
from sd_board_mount import Volume
from sd_board_select import OK
from sd_browser_page import BASE, CURSOR, NAMES, PATH, REVERSE, ROWS
from sd_browser_start import DEPTH
from sd_command_service import SELECTED
from sd_confirmation_test import COORDS, FAILED, HOME_FILES, ROW, TEMP
from sd_files import FILE, POSITION
from sd_independent import Independent, mkdir, opened
from sd_position import ACTIVE, MOUNTED, OFFSET, RECORD
from sd_reopen import STATUS
from sd_selection_cases import OTHER
import storage_replies as service

MODELS = b"1:/MODELS"
TWIN = MODELS+b"/SECOND.GCO"
SHORT = (b"A4.g", b"SECOND.g")
FULL = (b"PRINT.g", b"A0.g", b"A1.g", b"A2.g", b"A3.g")
NEXT, PREV, SECOND = (185, 162), (103, 162), (103, 70)
SELECT = b" Size:80\r\nFile selected\r\n"


class FolderBoard(Services):
	def stop(self, u, pc, width, stage):
		site = u.reg_read(REGS[0])
		if site in STAGES:
			m = self.m
			require(service.request(m, False) == site)
			self.scans.append((site, m.string(PATH), m.read(CURSOR), m.read(ROWS, 1)))
			return
		super().stop(u, pc, width, stage)


def media(sections, entries, k, folder):
	fs, _ = card(Independent(sections, entries), k, 2, PROFILE)
	v = Volume(k, 1, 0)
	sectors = {}
	if folder != ROOT:
		require(fs.call(mkdir, folder) == 0)
		sectors[folder] = v.data+fs.m.read(VOLUME+12)-2
	names = [folder+b"/"+label[:-1]+b"GCO" for label in FULL+SHORT]
	if folder != ROOT:
		names.insert(0, OTHER)
	for name in names:
		require(fs.call(opened, name, 7) == 0)
		fs.write((b"M114\n" if name == OTHER else b"M105\n")*16)
		sectors[name] = v.data+fs.m.read(FILE+16)-2
		fs.close()
	v.blocks = dict(fs.disks[0].blocks)
	if folder != ROOT:
		require(v.blocks[sectors[folder]][:11] == b".          " and sectors[TWIN] != sectors[OTHER])
	return v, sectors


def labels(m, count):
	def label(i):
		button = object_at(m, m.read(BASE+24*i, 2))
		return m.string(object_at(m, m.read(button+72, 2)))
	return tuple(label(i) for i in range(count))


def page(b, folder, visible):
	m = b.m
	require(m.read(PAGE, 1) == 2 and m.string(PATH) == folder and m.read(DEPTH, 1) == (folder != ROOT))
	require(m.read(ROWS, 1) == len(visible) and labels(m, len(visible)) == visible)
	for i, label in enumerate(visible):
		slot = 4-i if m.read(REVERSE, 1) else i
		require(m.string(NAMES+200*slot) == folder+b"/"+label[:-1]+b"GCO")
	require(m.read(FILE+MOUNTED, 1) and m.read(VOLUMES+4) == VOLUME)
	require(not m.read(FILE+ACTIVE, 1) and not m.read(PRINT+5, 1) and not m.read(STATUS, 1))
	require(b.eeprom[0x474:0x494] == b.u.mem_read(RECORD+40, 32) == bytes(32))
	outputs_off(b)


def listed(stack, link, v, folder):
	sections, entries, panel = link
	b = FolderBoard(sections, entries, bytes(2048), True)
	b.connect(stack, panel, v, dict(v.blocks), False)
	b.start(0x55)
	b.check()
	foreground([b], "Home")
	press([b], HOME_FILES, 2)
	if folder != ROOT:
		require(labels(b.m, 2) == (b"MODELS", b"SECOND.g"))
		press([b], ROW, 2)
	page(b, folder, FULL)
	return b


def refuse(b):
	m = b.m
	def snapshot():
		return (bytes(b.u.mem_read(FILE, ROWS+1-FILE)), bytes(b.u.mem_read(LOCKS, 24)),
			m.string(SELECTED), len(b.commands), len(b.disk.transfers), len(b.opens), len(b.scans))
	before = snapshot()
	report(b, b"M32 SECOND.GCO\n", FAILED)
	require(snapshot() == before and not b.dialogs)


def turn(b, folder, previous):
	start = len(b.scans)
	press([b], PREV if previous else NEXT, 2)
	site = service.PREVIOUS if previous else service.NEXT
	base = 7 if folder == ROOT else 5
	cursors = range(base-1, base-6, -1) if previous else range(base, base+3)
	require(b.scans[start:] == [(site, folder, n, i) for i, n in enumerate(cursors)])
	page(b, folder, FULL if previous else SHORT)


def retry(b, path, sectors):
	m = b.m
	require(m.read(PAGE, 1) == 3 and m.read(FILE) == m.read(LOCKS) == VOLUME)
	require(m.read(FILE+ACTIVE, 1) == m.read(STATUS, 1) == m.read(PRINT+5, 1) == 1)
	require(m.string(SELECTED) == path and m.read(FILE+16) == sectors[path]-b.volume.data+2)
	require(b.eeprom[0x474:0x494] == b.u.mem_read(RECORD+40, 32) == path.ljust(32, b"\0"))
	require(m.read(POSITION) == m.read(FILE+OFFSET) == 0)
	seeks = []
	def seek(u, pc, width, user):
		seeks.append((u.reg_read(REGS[0]), u.reg_read(REGS[1])))
	b.at(b.entries["q5_file_seek"], seek)
	mark = len(b.served)
	b.failure, b.fault = mark, 2
	foreground([b], "first sector")
	require(b.served[mark] == 2 and seeks == [(FILE, 0)] and b.opens[-2:] == [(path, 1)]*2)
	sectors_read = b.volume.mount_reads()+([sectors[MODELS]] if path == TWIN else [])+[sectors[path]]
	require(b.disk.transfers[mark:] == [(False, sectors[path], 1, True)]+[
		(False, n, 1, False) for n in sectors_read], b.disk.transfers[mark:], sectors_read)
	require(b.uart[-1] == (COORDS if path == OTHER else TEMP))
	require(m.string(SELECTED) == path and m.read(POSITION) == m.read(FILE+OFFSET) == 5)
	require(m.read(FILE+16) == sectors[path]-b.volume.data+2)
	b.check()
	report(b, b"M22\n", b"")
	require(not m.read(FILE) and not m.read(LOCKS) and not m.read(FILE+MOUNTED, 1))
	require(not m.read(PRINT+5, 1) and not m.read(STATUS, 1))


def scenario(link, v, sectors, folder, case):
	with ExitStack() as stack:
		b = listed(stack, link, v, folder)
		m = b.m
		refuse(b)
		before = bytes(b.u.mem_read(PATH, 100))
		previous = case == "previous"
		if previous:
			report(b, b"M23 NOFILE.GCO\n", FAILED)
			require(not m.read(FILE) and not m.read(LOCKS) and b.u.mem_read(PATH, 100) == before)
			report(b, b"M24\n", FAILED)
			page(b, folder, FULL)
			turn(b, folder, False)
		path = TWIN if case == "next" and folder == MODELS else OTHER
		report(b, b"M23 "+path[3:]+b"\n", SELECT)
		require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.string(SELECTED) == path)
		require(b.u.mem_read(PATH, 100) == before and b.opens[-1] == (path, 1))
		page(b, folder, SHORT if previous else FULL)
		refuse(b)
		turn(b, folder, previous)
		require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.string(SELECTED) == path)
		if case == "caption":
			# The visible file has the same basename as the idle M23 reader.
			press([b], SECOND, 21)
			require(m.read(DIALOG, 1) == 1 and caption(m, DIALOG+10) == TWIN[3:])
			require(m.string(SELECTED) == TWIN and not m.read(FILE) and not m.read(LOCKS))
			press([b], OK, 3)
			path = TWIN
			require(b.dialogs == [(service.SELECT, path), (service.START, path)])
		else:
			report(b, b"M24\n", b"")
			require(not b.dialogs)
		retry(b, path, sectors)
		require(not b.calls and not b.masked and b.disk.blocks == v.blocks)
		require(not any(w for w, _, _, _ in b.disk.transfers))
		return dict(boots=1, **{case: 1}, blocked=2, missing=int(previous), retries=1,
			m105=int(path == TWIN), m114=int(path == OTHER), scans=len(b.scans), sdio=len(b.served))


def exercise(sections, entries):
	total = Counter()
	link = sections, entries, ControlPanel(sections, entries)
	for k in (1000, 5000, 90000):
		for folder in (ROOT, MODELS):
			v, sectors = media(sections, entries, k, folder)
			cases = ("next", "previous") if folder == ROOT else ("next", "previous", "caption")
			for case in cases:
				total.update(scenario(link, v, sectors, folder, case))
	return dict(total)


def verify(archive, owners):
	sections, entries, imports = build.link_test(archive, owners, application=True,
		provider=build.SERVICE_MAIN, **GUARDS, panel_temperatures=True, guard_selection=True)
	require(not imports and entries.keys() == owners.keys())
	return exercise(sections, entries)


if __name__ == "__main__":
	print(sys.version, sys.executable, flush=True)
	print("PASS list, folder and retry", verify(*build.compile_sources()), flush=True)
