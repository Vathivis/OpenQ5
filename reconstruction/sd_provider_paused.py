"""Pause, refuse a replacement file, resume and retry the first failed read."""
from collections import Counter
from contextlib import ExitStack

from card_job_test import Services, running
from dispatch_m_test import NAME
from display_leveling import PAGE
from machine import REGS, require
from sd_blocks import LOCKS, VOLUME, VOLUMES
from sd_board_complete import foreground
from sd_board_job import CURSOR, HISTORY, ControlPanel
from sd_board_mount import send
from sd_board_resume import DONE, FAN, JOB
from sd_command_service import SELECTED
from sd_files import FILE, POSITION
from sd_position import OFFSET, RECORD
from sd_provider_paths import link
from sd_scan import LINE, SLOT
from sd_selection_cases import OTHER, media


class Trace(Services):
	def connect(self, *args):
		super().connect(*args)
		self.seeks = []
		self.played = []
		self.at(self.entries["q5_file_seek"], self.seeking)
		self.at(self.entries["q5_dispatch_command"], self.dispatch)

	def seeking(self, u, pc, width, user):
		self.seeks.append((u.reg_read(REGS[0]), u.reg_read(REGS[1])))

	def dispatch(self, u, pc, width, user):
		if u.reg_read(REGS[0]) == SLOT and self.m.read(SLOT+89, 1):
			self.played.append((self.m.string(LINE), self.m.read(POSITION), self.m.read(FILE+OFFSET)))


def paused(b):
	m = b.m
	running([b], 0, 2, 0)
	require(m.read(PAGE, 1) == 6 and m.read(CURSOR) == HISTORY)
	require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.read(LOCKS+10, 2) == 1)
	require(m.read(POSITION) == m.read(FILE+OFFSET) == 9 and m.string(SELECTED) == JOB)
	require(b.played == [(b"M106 S45", 9, 9)] and m.read(FAN, 1) == 45)
	require(not b.seeks and b.disk.blocks == b.volume.blocks)


def exercise(stack, sections, entries, panel, clusters, data):
	volume = media(clusters)
	b = Trace(sections, entries, bytes(2048), False)
	b.connect(stack, panel, volume, volume.blocks, False)
	b.start(0x5c)
	b.check()
	boards, m = [b], b.m
	send(boards, b"M32 PRINT.GCO\n")
	foreground(boards, "first line")
	send(boards, b"M25\n")
	paused(b)
	first = len(b.opens)
	for cmd in (b"M23 SECOND.GCO", b"M32 SECOND.GCO", b"M23 ABSENT.GCO"):
		send(boards, cmd+b"\n")
		require(b.uart[-1].endswith(b"Error:SD request failed\r\n") and len(b.opens) == first)
		require(m.string(NAME) == JOB)
		paused(b)
	foreground(boards, "paused poll")
	paused(b)
	send(boards, b"M24\n")
	running(boards, 1, 1, 1)
	require(m.read(PAGE, 1) == 3 and not b.seeks)
	require(m.read(POSITION) == m.read(FILE+OFFSET) == 9 and len(b.played) == 1)
	# Fail either the link read or the data read immediately after that link.
	b.failure = len(b.served)+int(data)
	b.fault = 2
	foreground(boards, "retry after pause")
	expected = volume.data+4 if data else volume.first
	require(b.disk.transfers[b.failure] == (False, expected, 1, True) and b.served[b.failure] == 2)
	require(b.seeks == [(FILE, 512)] and b.opens[first:] == [(JOB, 1)])
	require(b.played[1:] == [(b"M106 S75", 521, 521)] and m.read(FAN, 1) == 75)
	require(b.uart[-1] == b"Fanspeed:75\r\n" and m.string(SELECTED) == JOB)
	foreground(boards, "report")
	require(b.played[-1] == (b"M114", 526, 526) and len(b.played) == 3)
	foreground(boards, "EOF")
	require(b.uart[-1] == DONE and m.read(RECORD, 1) == b.eeprom[0x44c] == 0xa9)
	require(m.read(FILE) == m.read(LOCKS) == VOLUME)
	send(boards, b"M22\n")
	running(boards, 0, 0, 0)
	require(not m.read(FILE) and not m.read(LOCKS) and not m.read(VOLUMES+4))
	# Make sure the requested replacement really was present and can run
	# once the original handle is closed and the volume is mounted again.
	send(boards, b"M21\n")
	send(boards, b"M23 SECOND.GCO\n")
	require(b.uart[-1].endswith(b" Size:526\r\nFile selected\r\n") and m.string(SELECTED) == OTHER)
	send(boards, b"M24\n")
	foreground(boards, "new selection")
	require(b.played[-1] == (b"M106 S48", 9, 9) and m.read(FAN, 1) == 48)
	send(boards, b"M22\n")
	require(not m.read(FILE) and not m.read(LOCKS) and not m.read(VOLUMES+4))
	require(b.commands == [(32, JOB[3:]), (25, None), (23, OTHER), (32, OTHER[3:]),
		(23, b"1:/ABSENT.GCO"), (24, None), (22, None), (21, None), (23, OTHER), (24, None), (22, None)])
	require(b.disk.blocks == volume.blocks and not b.masked)
	b.check()
	return dict(resets=1, requests=len(b.commands), dispatched=len(b.played), sdio=len(b.served),
		link_errors=int(not data), data_errors=int(data), seeks=len(b.seeks))


def run(sections, entries):
	total = Counter()
	panel = ControlPanel(sections, entries)
	for clusters in (1000, 5000, 90000):
		for data in (False, True):
			with ExitStack() as stack:
				total.update(exercise(stack, sections, entries, panel, clusters, data))
	return dict(total)


def verify(archive, owners):
	return run(*link(archive, owners))
