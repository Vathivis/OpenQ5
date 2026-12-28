"""Run SD command and touch flows on the application with C service replacements."""
from contextlib import ExitStack

import browser_provider_test as browser
from browser_provider_test import LinkedBrowser
from display_dispatch_test import FLAGS
from display_print_test import PRINT
from machine import REGS, require
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import press
from sd_board_complete import foreground
from sd_board_job import BACK, DATA, JOB, LINES, OPTIONS, TOGGLE, ControlPanel, card, finish, progress
from sd_board_mount import send
from sd_board_select import OK
from sd_command_service import CARD_COMMAND, request
from sd_files import FILE, POSITION
from sd_position import ACTIVE, MOUNTED, OFFSET
from sd_reopen import STATUS


class Services(LinkedBrowser):
	executable = "application_services.elf"

	def connect(self, *args):
		super().connect(*args)
		self.commands = []

	def stop(self, u, pc, width, stage):
		if u.reg_read(REGS[0]) == CARD_COMMAND:
			# Inspect the C arguments without supplying a success code.
			self.commands.append(request(self.m))
			return
		super().stop(u, pc, width, stage)


def running(boards, active, status, timer):
	b, = boards
	m = b.m
	require((m.read(FILE+ACTIVE, 1), m.read(STATUS, 1), m.read(PRINT+5, 1)) == (active, status, timer))
	require(not m.read(FLAGS, 1))


def serial(boards):
	b, = boards
	m = b.m
	send(boards, b"M21\n")
	require(m.read(FILE+MOUNTED, 1) == 1)
	send(boards, b"M20\n")
	require(b.uart[-1].endswith(b"Begin file list\r\nQ5.CFG\r\nPRINT.GCO\r\nEnd file list\r\n"))
	send(boards, b"M23 PRINT.GCO\n")
	require(b.uart[-1].endswith(b" Size:157\r\nFile selected\r\n"))
	require(m.read(FILE) == m.read(LOCKS) == VOLUME)
	running(boards, 0, 0, 0)
	send(boards, b"M24\n")
	running(boards, 1, 1, 1)
	for index in range(2):
		foreground(boards, LINES[index])
		progress(boards, index+1, 1)
	send(boards, b"M25\n")
	running(boards, 0, 2, 0)
	foreground(boards, "idle during pause")
	send(boards, b"M27\n")
	require(b.uart[-1].endswith(b"SD printing byte 17/157\r\n"))
	progress(boards, 2, 0)
	send(boards, b"M24\n")
	running(boards, 1, 1, 1)
	foreground(boards, LINES[2])
	progress(boards, 3, 1)
	send(boards, b"M27\n")
	require(b.uart[-1].endswith(b"SD printing byte 26/157\r\n"))
	send(boards, b"M22\n")
	running(boards, 0, 0, 0)
	require(not m.read(FILE+MOUNTED, 1))
	progress(boards, 3, 0, False)
	require(b.commands == [(21, None), (20, b"1:"), (23, JOB), (24, None), (25, None),
		(27, None), (24, None), (27, None), (22, None)])
	# A fresh mount and M32 must reset both offsets and the history pointer.
	send(boards, b"M21\n")
	send(boards, b"M32 PRINT.GCO\n")
	require(b.commands[-1] == (32, b"PRINT.GCO"))
	running(boards, 1, 1, 1)
	progress(boards, 0, 1)
	foreground(boards, LINES[0])
	progress(boards, 1, 1)
	send(boards, b"M22\n")
	require(not b.visits["q5_file_seek"] and not m.read(FILE) and not m.read(LOCKS))
	return len(b.commands)


def touch(boards, abort):
	b, = boards
	m = b.m
	send(boards, b"M23 PRINT.GCO\n")
	send(boards, b"M24\n")
	press(boards, OPTIONS, 5)
	progress(boards, 4, 1)
	press(boards, TOGGLE, 6)
	progress(boards, 8, 1)
	require(m.read(FLAGS, 1) == 1)
	foreground(boards, "pause before file input")
	running(boards, 0, 2, 0)
	progress(boards, 8, 0)
	press(boards, TOGGLE, 5)
	require(m.read(FLAGS, 1) == 2)
	progress(boards, 8, 0)
	if abort:
		press(boards, OPTIONS, 21)
		progress(boards, 12, 1)
		press(boards, OK, 1)
		progress(boards, 16, 1)
		require(m.read(FLAGS, 1) == 4 and m.read(POSITION) == m.read(FILE+OFFSET) == 140)
		dispatched = b.visits["q5_dispatch_command"]
		for _ in range(2):
			foreground(boards, "stop before file input")
			running(boards, 0, 0, 0)
			progress(boards, 16, 0, False)
			require(b.visits["q5_dispatch_command"] == dispatched)
	else:
		press(boards, BACK, 3)
		progress(boards, 12, 1)
		finish(boards)
	require(not b.visits["q5_file_seek"] and not m.read(FILE) and not m.read(LOCKS))
	return len(b.commands)


def missing(boards):
	b, = boards
	send(boards, b"M23 ABSENT.GCO\n")
	require(b"SD request failed" in b.uart[-1])
	send(boards, b"M24\n")
	require(b"SD request failed" in b.uart[-1])
	before = b.visits["q5_dispatch_command"]
	foreground(boards, "absent file")
	require(not b.m.read(FILE) and not b.m.read(LOCKS) and b.visits["q5_dispatch_command"] == before)
	running(boards, 0, 0, 0)
	return len(b.commands)


def start(stack, sections, entries, panel, volume):
	# No configuration file. Use the actual Cartesian defaults for these
	# tests. The linked reader registers the volume on its first probe.
	b = Services(sections, entries, bytes(2048), False)
	b.connect(stack, panel, volume, volume.blocks, False)
	b.start(0x5c)
	b.check()
	send([b], b"M114\n")
	return [b]


def verify(sections, entries):
	panel = ControlPanel(sections, entries)
	commands = 0
	for check, args in ((serial, ()), (touch, (False,)), (touch, (True,)), (missing, ())):
		with ExitStack() as stack:
			boards = start(stack, sections, entries, panel, card(DATA))
			commands += check(boards, *args)
			b, = boards
			require(b.disk.blocks == b.volume.blocks and not b.masked)
			b.check()
	with ExitStack() as stack:
		boards = start(stack, sections, entries, panel, browser.Volume(5000, 1, 2048))
		require(browser.exercise(boards, False) == 32)
	return commands
