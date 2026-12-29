"""Verify the aliases of files and folders advertised on each serial port."""
from contextlib import ExitStack

from display_prompts import DIALOG
from display_targets_board import caption
from machine import REGS, require
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import press
from sd_board_capture import Observe, feed, snapshot
from sd_board_capture_paths import idle, post
from sd_board_complete import foreground
from sd_board_contract import FOLDER
from sd_board_job import ControlPanel
from sd_board_select import OK, choose
from sd_browser_page import NAMES, ROWS
from sd_command_service import CARD_COMMAND, SELECTED
from sd_confirmation_test import HOME_FILES, PROFILE, ROW, Prompt, Volume, card
from sd_files import FILE, POSITION
from sd_independent import Independent, mkdir, opened
from sd_position import ACTIVE, OFFSET
from sd_provider_stale_name import saved_name
from sd_reopen import STATUS
from sd_scan import DEBUG, LINE, SLOT
from storage_replies import SELECT, START
from transfer_buffer import frame
from transfer_update import wire
from display_file_list import BEGIN, END, ROOT, auxiliary

PREFIX = b"1:/"
CONFIG = (b"Q5.CFG", b"robin_nano_config.txt")
FILES = (b"BENCH", b"Bench cube.gcode", b"Bench cover.gcode", b"wait.gco", b"MixedCase.gcode")
CUBE, COVER = b"BENCHC~1.GCO", b"BENCHC~2.GCO"
DIRECTORY, LEAF = b"BENCHP~1", b"BLUECU~1.GCO"
NESTED = FOLDER+b"/Blue cube.gcode"


class Names(Observe, Prompt):
	def stop(self, u, pc, width, stage):
		if u.reg_read(REGS[0]) == CARD_COMMAND:
			self.samples.append(snapshot(self.m, CARD_COMMAND))
		super().stop(u, pc, width, stage)

	def finish(self, u, pc, width, unused):
		if self.m.read(SLOT+89, 1):
			self.lines.append(self.m.string(LINE))
		else:
			super().finish(u, pc, width, unused)


def medium(sections, entries, k):
	fs, _ = card(Independent(sections, entries), k, 2, PROFILE)
	for i, name in enumerate(FILES):
		require(fs.call(opened, PREFIX+name, 7) == 0)
		fs.write(b"M105\n" if i%2 else b"M114\n")
		fs.close()
	require(fs.call(mkdir, FOLDER) == 0 and fs.call(opened, NESTED, 7) == 0)
	fs.write(b"M105\n")
	fs.close()
	# Read identity by the full name before the first M20. Equal sizes
	# alone would miss selection of the wrong BENCH or BENCHC file.
	files = {}
	for path in [PREFIX+name for name in CONFIG+FILES]+[NESTED]:
		require(fs.call(opened, path) == 0)
		files[path] = fs.m.read(FILE+12), fs.m.read(FILE+16)
		fs.close()
	require(len({cluster for _, cluster in files.values()}) == len(files))
	v = Volume(k, 1, 0)
	v.blocks = dict(fs.disks[0].blocks)
	return v, files


def command(b, aux, number, name, rows):
	tag = b"M%d" % number
	data = tag+(b" "+name if name else b"")+b"\n"
	if aux:
		post([b], data, data)
	samples, uart = feed([b], b"" if aux else data)
	require(len(samples) == 2 and samples[0].text == samples[1].text == name, data, samples)
	output = (b"ok 0", *rows, b"Echo:"+tag+b" "+name)
	if aux:
		require(not uart and wire(b.m) == b"".join(frame(2, row+b"\n") for row in output))
	else:
		require(not wire(b.m) and uart == data+b"".join(row+b"\r\n" for row in output))


def reader(b, path, identity, active):
	m = b.m
	require(b.opens[-1] == (path, 1) and m.string(SELECTED) == path)
	require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.read(LOCKS+10, 2) == 1)
	require((m.read(FILE+12), m.read(FILE+16)) == identity)
	require(m.read(FILE+ACTIVE, 1) == m.read(STATUS, 1) == active)


def play(b, path, identity, expected):
	reader(b, path, identity, 1)
	saved_name(b, path)
	foreground([b], "read")
	require(b.lines[-1] == expected and b.m.read(FILE+OFFSET) == b.m.read(POSITION) == 5)
	foreground([b], "EOF")
	require(not b.m.read(STATUS, 1) and not b.m.read(FILE+ACTIVE, 1))


def listing(aux):
	return CONFIG+(FILES[0], CUBE, COVER, b"Wait.gco" if aux else FILES[3], FILES[4], DIRECTORY)


def serial(b, files, aux):
	root = listing(aux)
	if aux:
		b.send(b"M114\n")
		idle([b])
		auxiliary([b], ROOT, (BEGIN, *root, END))
		auxiliary([b], PREFIX+DIRECTORY, (BEGIN, LEAF, END))
	else:
		command(b, False, 20, b"", (BEGIN, *root, END))
		command(b, False, 20, PREFIX+DIRECTORY, (BEGIN, LEAF, END))
	# Try every published file and the nested file by its alias path.
	prefix = PREFIX if aux else b""
	for visible, full in zip(root[:-1]+(DIRECTORY+b"/"+LEAF,), files, strict=True):
		expected = files[full]
		command(b, aux, 23, prefix+visible, (b" Size:%d" % expected[0], b"File selected"))
		reader(b, PREFIX+visible, expected, 0)
	starts(b, files, aux)


def starts(b, files, aux):
	prefix = PREFIX if aux else b""
	for name, original, expected in ((CUBE, PREFIX+FILES[1], b"M105"), (COVER, PREFIX+FILES[2], b"M114"),
			(DIRECTORY+b"/"+LEAF, NESTED, b"M105")):
		command(b, aux, 32, prefix+name, ())
		play(b, PREFIX+name, files[original], expected)
	require(b.lines == [b"M105", b"M114", b"M105"])


def touch(b, files):
	foreground([b], "Home")
	press([b], HOME_FILES, 2)
	expected = tuple(PREFIX+name for name in FILES[1:])+(FOLDER,)
	require(b.m.read(ROWS, 1) == 5 and tuple(b.m.string(NAMES+i*200) for i in range(5)) == expected)
	path = expected[0]
	choose([b], ROW, path)
	require(caption(b.m, DIALOG+10) == FILES[1])
	press([b], OK, 3)
	require(b.dialogs == [(SELECT, path), (START, path)])
	play(b, path, files[path], b"M105")


def verify(sections, entries):
	panel = ControlPanel(sections, entries)
	for k in (1000, 5000, 90000):
		v, files = medium(sections, entries, k)
		for aux in (False, True, None):
			with ExitStack() as stack:
				b = Names(sections, entries, bytes(2048), True)
				b.connect(stack, panel, v, dict(v.blocks), False)
				b.requests, b.lines = b.commands, []
				b.start(0x55)
				b.m.write(DEBUG, 1, 1)
				if aux is None:
					touch(b, files)
				else:
					serial(b, files, aux)
				require(b.disk.blocks == v.blocks and not any(w for w, *_ in b.disk.transfers))
				b.check()
	return dict(boots=9, lists=12, selected=48, named_starts=18, full_touch_names=3)
