"""Check the real directory provider and the file handles after a page change."""
from contextlib import ExitStack
from struct import pack

from cold_start import report
from display_leveling import PAGE
from machine import require
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import BUFFER, ROOT, press, scratch
from sd_board_complete import foreground
from sd_board_contract import create
from sd_board_filter import BACK, FORWARD, HOME
from sd_board_job import ControlPanel
from sd_board_root import notice_font
from sd_board_select import choose
from sd_board_stale import page_state
from sd_browser_event import SELECTED
from sd_browser_page import NAMES, REVERSE, ROWS, STATE, TYPES
from sd_browser_start import BASE, COUNT, CURSOR, LEVELS, PATH, WINDOW
from sd_confirmation_test import JOB, OTHER, Prompt, media
from sd_files import FILE
from sd_provider_root_retry import exercise as root_retry
import storage_replies as service

FIRST = (JOB, OTHER, b"1:/A.G", b"1:/BOX", b"1:/B.GCO")
LAST = b"1:/C.GCO"
GAP = (181, 70)


def listing(stack, sections, entries, panel, k, extra):
	v = media(sections, entries, k)
	b = Prompt(sections, entries, bytes(2048), True)
	b.connect(stack, panel, v, dict(v.blocks), False)
	b.start(0x55)
	foreground([b], "Home")
	with scratch([b]):
		for path in FIRST[2:]+extra:
			create([b], path, None if path == FIRST[3] else b"M105\n")
	press([b], HOME, 2)
	m = b.m
	require(b.scans == [service.PAGE]*7 and m.string(PATH) == ROOT and m.read(CURSOR) == 7)
	require(m.read(ROWS, 1) == 5 and not m.read(REVERSE, 1))
	require(tuple(m.string(NAMES+i*200) for i in range(5)) == FIRST)
	require(b.u.mem_read(TYPES, 5) == bytes([0, 0, 0, 1, 0]))
	return b


def short_page(b):
	m = b.m
	report(b, b"M23 SECOND.GCO\n", b" Size:5\r\nFile selected\r\n")
	require(m.string(PATH) == ROOT and m.string(SELECTED) == OTHER)
	old = m.read(BASE+48, 2)
	press([b], FORWARD, 2)
	require(b.scans[-2:] == [service.NEXT]*2 and m.read(STATE, 1) == 2)
	require(m.read(CURSOR) == 9 and m.read(ROWS, 1) == 1 and m.string(NAMES) == LAST)
	require(m.read(LEVELS+8) == 1 and not m.read(COUNT))
	# A physical tap on the blank area reaches the parent. Separately,
	# deliver the previous third button's release to the new window.
	press([b], GAP, 2)
	require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.string(SELECTED) == OTHER)
	with scratch([b]):
		require(old and not b.call("window_valid", (old,)))
		require(b.call("window_at", GAP) == m.read(WINDOW, 2))
		m.write(BUFFER, pack("<IHHI", 0x26, m.read(WINDOW, 2), old, 2))
		b.call("browser_event", (BUFFER,))


def verify(sections, entries):
	panel = ControlPanel(sections, entries)
	with ExitStack() as stack:
		b = listing(stack, sections, entries, panel, 5000, (LAST,))
		m, disk = b.m, dict(b.disk.blocks)
		short_page(b)
		require(m.read(PAGE, 1) == 2 and b.u.mem_read(NAMES+200, 805) == bytes(805))
		require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.string(SELECTED) == OTHER)
		press([b], BACK, 2)
		require(b.scans[-5:] == [service.PREVIOUS]*5 and m.read(REVERSE, 1) == 1)
		require(tuple(m.string(NAMES+i*200) for i in reversed(range(5))) == FIRST)
		require(b.u.mem_read(TYPES, 5) == bytes([0, 1, 0, 0, 0]))
		press([b], FORWARD, 2)
		choose([b], (23, 70), LAST)
		require(not m.read(FILE) and not m.read(LOCKS) and b.disk.blocks == disk)
		b.check()
	with ExitStack() as stack:
		b = listing(stack, sections, entries, panel, 90000, ())
		before = page_state(b.m)
		press([b], FORWARD, 2)
		require(b.scans[-1] == service.NEXT and not b.m.read(ROWS, 1))
		require(b.m.read(STATE, 1) == 2 and page_state(b.m) == before)
		choose([b], GAP, FIRST[2])
		b.check()
	# The shared fixture uses the actual three-second empty notice and
	# a separate root CRC error, followed by a successful rescan.
	notice_font(panel)
	for failed in (False, True):
		with ExitStack() as stack:
			stats = root_retry(stack, sections, entries, panel, 1000, failed)
			require(stats["faults"] == int(failed) and stats["commands"] == 1)
	return dict(boots=4, short_page=1, stale_release=1, full_page=1, empty=1, crc=1)
