"""Trace file and control state across real running, paused and finished pages."""
from contextlib import ExitStack
from struct import pack

from display_confirm import ACTIONS
from display_dispatch_test import FLAGS
from display_leveling import PAGE
from display_panel_linked import HOME_KEYS, HOME_SMALL, test_flash
from display_print_test import PRINT
from display_prompts import DIALOG
from machine import FLASH, require
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import ICONS, ROOT, boot, call, directory, paint, press, scratch
from sd_board_complete import foreground
from sd_board_mount import compare, models
from sd_board_resume import DONE, FAN, JOB
from sd_board_retry import OPTIONS
from sd_board_select import OK, PRINT_KEYS, DialogBoard, DialogPanel, confirm
from sd_board_swap import LENGTH, card
from sd_board_touch import PAUSED, RUNNING, JobPanel
from sd_browser_event import SELECTED
from sd_files import FILE, POSITION
from sd_open import CFG, SAMPLE
from sd_position import ACTIVE, OFFSET, RECORD
from sd_reopen import STATUS
import storage_replies as service

HISTORY, CURSOR = FILE+0x8f0, FILE+0x940
PAUSE, REQUEST = 0x2000c3c4, 0x2000c89a
TOGGLE, BACK = (22, 75), (260, 163)
LINES = tuple(b"G1 F600\n" if i in (0, 7, 8, 12, 16) else b"M106 S%d\n" % (30+i) for i in range(18))
DATA = b"".join(LINES)


class ControlPanel(DialogPanel):
	def __init__(self, sections, entries):
		super().__init__(sections, entries)
		self.extra.update(JobPanel(sections, entries).extra)
		self.extra[FLASH+0x2e0d0] = b"Pr\0"
		icons = [(name, 32, 35) for name in HOME_SMALL]
		icons.extend((name, 78, 104) for name in HOME_KEYS+ICONS+PRINT_KEYS+PAUSED+RUNNING)
		self.files = test_flash(self.extra, icons, 0)
		self.files.update({0: pack("<I", 0xaa558761), 0x600000: bytes(4)})


def start_job(boards, previous=0):
	# A directory read supplies the two rows. Dialog inputs alone do not open it.
	for b in boards:
		b.dialogs.clear()
	items = directory(boards, ROOT, [(CFG, SAMPLE), (JOB, DATA)])
	paint(boards, (270, 125), service.PAGE, ROOT, 0, items, 0)
	press(boards, (103, 70), 21)
	for b in boards:
		require(b.m.read(DIALOG, 1) == 1 and b.m.string(SELECTED) == JOB and not b.m.read(FILE))
	confirm(boards, JOB, 1)
	with scratch(boards):
		m = call(boards, 0, "file_open", FILE, SELECTED, 1)
		require(m.read(FILE+12) == len(DATA) and m.read(LOCKS) == VOLUME)
	for b in boards:
		m = b.m
		require(not m.read(FILE+ACTIVE, 1) and not m.read(POSITION))
		require(m.read(FILE+OFFSET) == previous)
		require(m.read(CURSOR) == (HISTORY+20 if previous else 0))
		# Explicit inputs at the poll. Use the same first history slot as recovery.
		m.write(LENGTH, m.read(FILE+12))
		m.write(FILE+OFFSET, 0)
		m.write(CURSOR, HISTORY)
		m.write(FILE+ACTIVE, 1, 1)
	compare(boards, "selected job inputs")


def history(m, positions):
	require(m.read(CURSOR) == HISTORY+4*len(positions), "cursor", m.read(CURSOR), positions)
	for slot, value in enumerate(positions):
		require(m.read(HISTORY+4*slot) == value, slot, value, m.read(HISTORY+4*slot))


def handle(m, length, offset, active, opened=True):
	require(m.read(FILE) == m.read(LOCKS) == (VOLUME if opened else 0))
	require(m.read(LOCKS+10, 2) == int(opened) and not m.read(LOCKS+12))
	require(m.read(FILE+12) == m.read(LENGTH) == length)
	require(m.read(POSITION) == m.read(FILE+OFFSET) == offset, m.read(POSITION), m.read(FILE+OFFSET), offset)
	require(m.read(FILE+ACTIVE, 1) == active and m.string(SELECTED) == JOB)


def progress(boards, count, active, opened=True):
	offset = 0
	positions = []
	for line in LINES[:count]:
		offset += len(line)
		if line.startswith(b"G1"):
			positions.append(offset)
	for b in boards:
		handle(b.m, len(DATA), offset, active, opened)
		history(b.m, positions)
		b.check()


def request(boards, index, action, flag, running):
	for b in boards:
		m = b.m
		require(m.read(FLAGS, 1) == flag and m.read(PRINT+5, 1) == running)
		require(m.read(ACTIONS+2*index, 2) == action and m.read(ACTIONS+40, 2) == (index+1)*0x101)


def respond(boards, active):
	# Explicit service inputs. These are deliberately separate from actions.
	for b in boards:
		b.m.write(FILE+ACTIVE, active, 1)
		b.m.write(FLAGS, 0, 1)
	compare(boards, "control reply")


def pause_resume(boards):
	press(boards, OPTIONS, 5)
	progress(boards, 4, 1)
	press(boards, TOGGLE, 6)
	progress(boards, 8, 1)
	request(boards, 0, 1014, 1, 0)
	for b in boards:
		require(b.m.read(PAUSE, 1) == b.m.read(REQUEST, 1) == 1)
	# File input precedes the UI event. The move on the release still runs.
	respond(boards, 0)
	foreground(boards, "paused poll")
	progress(boards, 8, 0)
	press(boards, TOGGLE, 5)
	progress(boards, 8, 0)
	request(boards, 1, 1015, 2, 1)
	for b in boards:
		require(not b.m.read(PAUSE, 1) and b.m.read(REQUEST, 1) == 1)
	respond(boards, 1)
	press(boards, BACK, 3)
	progress(boards, 12, 1)


def finish(boards):
	for i in range(12, len(LINES)):
		foreground(boards, LINES[i])
		progress(boards, i+1, 1)
	require(boards[-1].m.read(FAN, 1) == 47)
	foreground(boards, "end of file")
	progress(boards, len(LINES), 0)
	for b in boards:
		m = b.m
		require(b.uart[-1] == DONE and not m.read(STATUS, 1) and m.read(PAGE, 1) == 3)
		require(m.read(RECORD, 1) == b.eeprom[0x44c] == 0xa9)
	with scratch(boards):
		call(boards, 16, "fat_unlink", SELECTED)
	press(boards, OPTIONS, 1)
	progress(boards, len(LINES), 0, False)


def abort(boards):
	press(boards, OPTIONS, 5)
	progress(boards, 4, 1)
	press(boards, OPTIONS, 21)
	progress(boards, 8, 1)
	for b in boards:
		require(not b.m.read(DIALOG, 1) and not b.m.read(FLAGS, 1))
	press(boards, OK, 1)
	progress(boards, 12, 1)
	request(boards, 2, 1108, 4, 1)
	# With no reply at the next poll, another move still runs on the home page.
	foreground(boards, "stop requested without a reply")
	progress(boards, 13, 1)
	request(boards, 2, 1108, 4, 1)
	respond(boards, 0)
	with scratch(boards):
		call(boards, 0, "file_close", FILE)
	foreground(boards, "explicit stop and close")
	progress(boards, 13, 0, False)


def exercise(boards, select=start_job):
	visits = boards[-1].visits
	start = visits.copy()
	select(boards, 0)
	progress(boards, 0, 1)
	pause_resume(boards)
	finish(boards)
	select(boards, len(DATA))
	progress(boards, 0, 1)
	abort(boards)
	delta = visits-start
	require(not delta["q5_file_seek"] and delta["q5_file_open"] == 2 and delta["q5_file_close"] == 2)
	require(delta["q5_record_position"] == 9 and delta["q5_dispatch_command"] == 31+2*(select is start_job))
	for b in boards:
		require(b.disk.blocks == b.volume.blocks and not b.masked and not b.calls)
		require(b.opens[-2:] == [(JOB, 1), (JOB, 1)] and b.m.read(PAGE, 1) == 1)
		require(not b.m.read(STATUS, 1) and b.chip.access == boards[0].chip.access)
		b.check()
	b = boards[0]
	return dict(resets=1, serial=1+2*(select is start_job), dispatched=31, touches=14,
		positions=delta["q5_record_position"], sdio=len(b.served), eeprom=b.chip.access.total())


def verify(sections, entries, raw=None, offsets=None):
	panel = ControlPanel(sections, entries)
	with ExitStack() as stack:
		boards = boot(stack, models(sections, entries, raw, offsets), panel, card(DATA), DialogBoard)
		return exercise(boards)
