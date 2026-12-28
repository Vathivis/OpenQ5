"""Exercise the independent scanner and long-name retry with no supplied replies."""
from collections import Counter
from contextlib import ExitStack

from card_job_test import running, start
from dispatch_m_test import NAME
from machine import require
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import press
from sd_board_complete import foreground
from sd_board_filter import DATA, LONG, navigate
from sd_board_job import ControlPanel, OK
from sd_board_mount import Volume
from sd_board_resume import DONE, FAN
from sd_command_service import SELECTED
from sd_files import FILE, POSITION
from sd_position import OFFSET, RECORD
import storage_replies as service


def exercise(stack, sections, entries, panel, clusters):
	v = Volume(clusters, 1, 2048)
	boards = start(stack, sections, entries, panel, v)
	b, = boards
	m = b.m
	before = b.visits.copy()
	snapshot = navigate(boards)
	during = b.visits-before
	# One directory pass measures the card. Each linked scan opens
	# that directory and reads through its requested record.
	require(during["q5_directory_open"] == 1+len(b.scans))
	require(during["q5_directory_read"] == 12+sum(row[2]+1 for row in b.scans))
	press(boards, OK, 3)
	require(b.dialogs == [(service.SELECT, LONG), (service.START, LONG)])
	require(b.opens[-1] == (LONG, 1) and m.read(FILE+12) == len(DATA))
	sector = v.data+(m.read(FILE+16)-2)*v.size
	first = len(b.opens)
	for command in (b"M23 END.GCO\n", b"M32 END.GCO\n"):
		b.send(command)
		require(b.uart[-1].endswith(b"Error:SD request failed\r\n") and len(b.opens) == first)
		require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.read(LOCKS+10, 2) == 1)
		require(m.string(SELECTED) == m.string(NAME) == LONG)
		require(not m.read(FILE+OFFSET) and not m.read(POSITION))
		running(boards, 1, 1, 1)
	b.failure = len(b.served)
	b.fault = 2
	foreground(boards, "CRC on the selected file")
	require(b.disk.transfers[b.failure] == (False, sector, 1, True) and b.served[b.failure] == 2)
	require(b.opens[first:] == [(LONG, 1)] and b.visits["q5_file_seek"] == 1)
	require(m.read(POSITION) == m.read(FILE+OFFSET) == len(DATA) and m.read(FAN, 1) == 98)
	require(b.uart[-1] == b"Fanspeed:98\r\n" and m.string(SELECTED) == LONG)
	foreground(boards, "EOF after directory selection")
	require(b.uart[-1] == DONE and m.read(RECORD, 1) == b.eeprom[0x44c] == 0xa9)
	b.send(b"M22\n")
	require(not m.read(FILE) and not m.read(LOCKS) and b.disk.blocks == snapshot)
	require(b.commands == [(23, b"1:/END.GCO"), (32, b"END.GCO"), (22, None)])
	b.check()
	return dict(boots=1, scans=len(b.scans), reads=during["q5_directory_read"], refused=2,
		reopened=1, sdio=len(b.served))


def verify(sections, entries):
	panel = ControlPanel(sections, entries)
	total = Counter()
	for clusters in (1000, 5000, 90000):
		with ExitStack() as stack:
			total.update(exercise(stack, sections, entries, panel, clusters))
	return dict(total)
