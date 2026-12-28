"""Apply the normal file and control checks to the independent C browser service."""
from collections import Counter
from contextlib import ExitStack
from pathlib import Path

import browser_provider_test as provider
import build
from display_prompts import DIALOG
from machine import REGS, require
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import ROOT, boot, call, press, scratch, systems_for
from sd_board_contract import page
from sd_board_complete import foreground
from sd_board_job import (CURSOR, DATA, HISTORY, OPTIONS, TOGGLE, ControlPanel, exercise,
	handle, progress, request, respond)
from sd_board_resume import DONE, JOB
from sd_board_select import OK
from sd_board_swap import LENGTH, card
from sd_browser_event import SELECTED
from sd_files import FILE, POSITION
from sd_position import ACTIVE, OFFSET, RECORD
import storage_replies as service


class JobProvider(provider.LinkedBrowser):
	def connect(self, *args):
		super().connect(*args)
		self.phases = []

	def stop(self, u, pc, width, stage):
		site = u.reg_read(REGS[0])
		# Inspect the registers and job state before each linked ARM call.
		# No app result is supplied for scan, selection or activation.
		if site in (service.SELECT, service.START):
			m = self.m
			self.phases.append((site, m.read(FILE), m.read(LOCKS), m.read(POSITION), m.read(FILE+OFFSET),
				m.read(LENGTH), m.read(FILE+ACTIVE, 1), m.read(CURSOR)))
		super().stop(u, pc, width, stage)


def choose(boards, data, held=False):
	b, = boards
	m = b.m
	b.dialogs.clear()
	# The independent scanner skips the first row and selects PRINT.GCO.
	page(boards, (270, 125), service.PAGE, ROOT, [False, (JOB, data)], range(3), (1,), (1, 0, 0), 3)
	press(boards, (30, 65), 21)
	require(m.read(DIALOG, 1) == 1 and m.string(SELECTED) == JOB and bool(m.read(FILE)) == held)
	before = b.visits.copy()
	press(boards, OK, 3)
	return b.visits-before


def select(boards, previous, data=DATA):
	b, = boards
	m = b.m
	counts = choose(boards, data)
	require(counts["q5_file_open"] == 1 and not counts["q5_dispatch_command"])
	require(b.dialogs == [(service.SELECT, JOB), (service.START, JOB)])
	prior = HISTORY+20 if previous else 0
	expected = [(service.SELECT, 0, 0, previous, previous, previous, 0, prior),
		(service.START, VOLUME, VOLUME, 0, 0, len(data), 0, prior)]
	require(b.phases[-2:] == expected, b.phases[-2:], expected)
	require(m.read(FILE+ACTIVE, 1) == 1 and m.read(CURSOR) == HISTORY)


def normal(boards):
	summary = exercise(boards, select)
	b, = boards
	require(len(b.scans) == 6 and len(b.phases) == 4)
	return summary["touches"], summary["dispatched"]


def empty(boards):
	b, = boards
	select(boards, 0, b"")
	handle(b.m, 0, 0, 1)
	foreground(boards, "empty job")
	require(b.uart[-1] == DONE and b.m.read(RECORD, 1) == b.eeprom[0x44c] == 0xa9)
	handle(b.m, 0, 0, 0)
	press(boards, OPTIONS, 1)
	handle(b.m, 0, 0, 0, False)
	require(b.m.read(CURSOR) == HISTORY)
	return 4, 0


def held(boards):
	b, = boards
	select(boards, 0)
	press(boards, OPTIONS, 5)
	press(boards, TOGGLE, 6)
	progress(boards, 8, 1)
	request(boards, 0, 1014, 1, 0)
	respond(boards, 0)
	press(boards, OPTIONS, 21)
	press(boards, OK, 1)
	progress(boards, 8, 0)
	request(boards, 1, 1108, 4, 0)
	# Acknowledge stop but deliberately omit close. The next selection
	# must not overwrite the previous handle or leak a second reader.
	respond(boards, 0)
	old = bytes(b.u.mem_read(FILE, 0x228))
	counts = choose(boards, DATA, True)
	require(b.dialogs == [(service.SELECT, JOB)])
	require(not counts["q5_file_open"] and not counts["q5_file_close"])
	foreground(boards, "confirmation with previous handle still open")
	progress(boards, 8, 0)
	require(b.u.mem_read(FILE, 0x228) == old)
	with scratch(boards):
		call(boards, 0, "file_close", FILE)
	progress(boards, 8, 0, False)
	return 10, 8


def cases(sections, entries, checks):
	panel = ControlPanel(sections, entries)
	total = Counter()
	for test in checks:
		with ExitStack() as stack:
			volume = card(b"" if test is empty else DATA)
			boards = boot(stack, systems_for(sections, entries, None, None), panel, volume, JobProvider)
			b, = boards
			before = b.visits.copy()
			touches, dispatched = test(boards)
			counts = b.visits-before
			require(counts["q5_dispatch_command"] == dispatched and not counts["q5_file_seek"])
			require(counts["q5_file_open"] == counts["q5_file_close"] == (2 if test is normal else 1))
			require(b.disk.blocks == volume.blocks and not b.calls and not b.masked)
			b.check()
			total.update(resets=1, serial=1, dispatched=dispatched, touches=touches, scans=len(b.scans),
				phases=len(b.phases), positions=counts["q5_record_position"], sdio=len(b.served),
				eeprom=b.chip.access.total())
	return dict(total)


def verify(archive, owners):
	source = Path(provider.__file__).with_name("browser_provider.c")
	sections, entries, imports = build.link_test(archive, owners, application=True, provider=source)
	require(not imports and entries.keys() == owners.keys())
	return cases(sections, entries, (normal, empty, held))
