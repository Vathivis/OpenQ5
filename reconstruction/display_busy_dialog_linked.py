"""Trace selected paths, clocks and overrides before a supplied SELECT failure."""
from contextlib import ExitStack
from itertools import product
from struct import pack

from display_card_requests_linked import ACTIVE, with_replies
from display_confirm import DIALOG, MENU, UI
from display_flash_linked import substitute
from display_job_requests_linked import MESSAGE, STATE, audit, path, setup
from display_leveling import PAGE
from display_network_linked import object_at
from display_panel_linked import Standalone
from display_print_test import PRINT
from machine import SRAM, require
from sd_browser_page import BASE, NAMES, REVERSE, ROWS, TYPES, WINDOW
from sd_command_service import SELECTED
from sd_files import FILE, descriptor
from sd_position import OFFSET
from storage_replies import SELECT


CURRENT = b"1:/SECOND.GCO"
PROPOSED = b"1:/PRINT.GCO"
SPEED, FLOW = SRAM+0x20c8, SRAM+0x20cc


def exercise(pair):
	m = pair.rewrite
	if hasattr(pair, "original"):
		audit(pair.original)

	def report(unit, label, value, *_):
		unit.events.append(("override", unit.string(label), value))

	def refuse(unit, site):
		# The supplied reply is the first external effect. The original
		# selection and start services cannot be reached in the mapped code.
		require(site == SELECT and unit.string(SELECTED) == requested)
		require(path(unit) == (3,) and unit.read(PAGE, 1) == 3)
		require(unit.read(PRINT, 6) == 1 << 40)
		require(unit.read(SPEED) == unit.read(FLOW) == 100)
		require(unit.read(UI+0x1e4) == unit.read(UI+0x1e8) == 100)
		return 0

	def restore_browser(unit, *_):
		unit.events.append(("return", path(unit)))

	def running_state(status):
		pair.write(STATE, status, 1)
		pair.write(ACTIVE, int(status == 1), 1)
		pair.write(FILE, file)
		pair.write(FILE+OFFSET, 25)
		pair.write(FILE+0x45c, 350)
		pair.write(SELECTED, CURRENT+b"\0")
		pair.write(PRINT, pack("<H4B", 3, 5, 7, 0, status == 1))
		pair.write(SPEED, 137)
		pair.write(FLOW, 82)
		pair.write(UI+0x1e4, 137)
		pair.write(UI+0x1e8, 82)

	def intact(status):
		require(m.read(STATE, 1) == status and m.read(ACTIVE, 1) == int(status == 1))
		require(m.cpu.mem_read(FILE, len(file)) == file and m.read(FILE+OFFSET) == 25)

	def prior(status):
		intact(status)
		require(m.cpu.mem_read(PRINT, 6) == pack("<H4B", 3, 5, 7, 0, status == 1))
		require(m.read(SPEED) == m.read(UI+0x1e4) == 137)
		require(m.read(FLOW) == m.read(UI+0x1e8) == 82)

	file = descriptor(350, start=8, cluster=8, position=25)
	with ExitStack() as stack:
		initial = setup(pair, stack)
		stack.enter_context(substitute(pair, {"display_clear": lambda *_: 0,
			"label_int_line": report, "menu_02": restore_browser}))
		stack.enter_context(with_replies(pair, (SELECT,), refuse))
		for status, reverse, confirm in product((1, 2, 4), (0, 1), (False, True)):
			# Include a job which starts after the confirmation became visible.
			for later in ((False, True) if status == 1 else (False,)):
				pair.write(SRAM, initial)
				pair.write(UI+0x1d8, 0, 1)
				pair.write(MENU, b"\x01\x02")
				pair.write(MENU+50, 1, 1)
				pair.write(PAGE, 2, 1)
				pair.write(WINDOW, 0, 2)
				pair.write(BASE, 0x254, 2)
				pair.write(ROWS, 1, 1)
				pair.write(REVERSE, reverse, 1)
				slot = 4 if reverse else 0
				pair.write(NAMES+200*slot, PROPOSED+b"\0")
				pair.write(TYPES+slot, 0, 1)
				if not later:
					running_state(status)
				else:
					pair.write(STATE, 0, 1)
				pair.write(MESSAGE, pack("<ihhI", 38, 0, 0x254, 2))
				pair.call("browser_event", MESSAGE, limit=2000000)
				require(path(m) == (1, 2, 21) and m.read(DIALOG, 1) == 1)
				require(m.string(SELECTED) == PROPOSED)
				# This is an independent job input in the later case. No
				# serial implementation or selection behavior is assumed.
				if later:
					running_state(status)
				requested = CURRENT if later else PROPOSED
				prior(status)
				handle = m.read(DIALOG+4, 2)
				source = m.read(DIALOG+(12 if confirm else 14), 2)
				require(m.read(object_at(m, source)+22, 2) == handle)
				pair.write(MESSAGE, pack("<ihhI", 38, -1, -1, 2))
				pair.call("window_send_parent", source, MESSAGE, limit=2000000)
				require(m.read(MESSAGE+4, 2) == handle and m.read(MESSAGE+6, 2) == source)
				actual = [e for e in m.events if e[0] in ("override", "request", "return")]
				if confirm:
					require(actual == [("override", b"FlowMultiply:", 100),
						("override", b"SpeedMultiply:", 100), ("request", SELECT, FILE, requested, 0)], actual)
					require(path(m) == (3,) and m.read(PRINT, 6) == 1 << 40)
					intact(status)
				else:
					require(actual == [("return", (1, 2))], actual)
					prior(status)
				require(m.string(SELECTED) == requested)


def self_test(sections, entries):
	pair = Standalone(sections, entries)
	exercise(pair)
	return pair.count


def verify(pair):
	pair.reset()
	exercise(pair)
