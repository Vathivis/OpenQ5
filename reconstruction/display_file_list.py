"""Exercise the actual M20 command and the C directory reader on both UARTs."""
from collections import Counter

from cold_start import outputs_off
from machine import require
from sd_blocks import LOCKS
from sd_board_capture import feed
from sd_board_capture_paths import idle, post
from sd_board_contract import FOLDER
from sd_board_mount import Volume
from sd_command_service import SELECTED
from sd_files import FILE
from sd_independent import Files, Independent, mkdir, opened
from sd_provider_paths import boot
from transfer_buffer import frame
from transfer_update import wire


BEGIN, END, ERROR = b"Begin file list", b"End file list", b"Error:SD request failed"
ROOT = b"1:"
EMPTY = FOLDER+b"/EMPTY"
SHORT = (b"wait.gco", b"busy.GCO", b"waiting for nozzle.gcode", b"busy now.Gcode", b"WAIT.GCO2", b"X.gco")
LONG = tuple((b"label%d" % n).ljust(n-6, b"x")+b".gcode" for n in range(250, 254))
NAMES = SHORT+LONG
VISIBLE = (b"Wait.gco", b"Busy.GCO", b"Waiting for nozzle.gcode", b"Busy now.Gcode",
	*SHORT[4:], LONG[0], b"LABEL2~2.GCO", b"LABEL2~3.GCO", b"LABEL2~4.GCO")
PRIMARY = (b"Q5.CFG", b"Bench prints", *SHORT[:2])
FATS = (1000, 5000, 90000)


def card(sections, entries, k):
	fs = Files(Independent(sections, entries), k, 2, 1, 0)
	fs.start(0x55)
	require(fs.call(mkdir, FOLDER) == fs.call(mkdir, EMPTY) == 0)
	for name in SHORT[:2]:
		require(fs.call(opened, b"1:/"+name, 7) == 0)
		fs.close()
	for i, name in enumerate(NAMES):
		require(fs.call(opened, FOLDER+b"/"+name, 7) == 0)
		fs.write(bytes([i+1]))
		fs.close()
	volume = Volume(k, 1, 0)
	volume.blocks = dict(fs.disks[0].blocks)
	return fs, volume


def auxiliary(boards, path, lines):
	b, = boards
	data = b"M20 "+path+b"\n"
	post(boards, data, data)
	before = len(b.requests)
	samples, uart = feed(boards, b"")
	require(not uart and len(samples) == 2 and samples[0].text == path)
	require(b.requests[before:] == [(20, path)])
	expected = b"".join(frame(2, line+b"\n") for line in (b"ok 0", *lines, b"Echo:M20 "+path))
	actual = wire(b.m)
	require(actual == expected, path, actual, expected)
	outputs_off(b)
	b.check()


def primary(boards, command, argument, left=0):
	b, = boards
	samples, uart = feed(boards, command, left=left)
	require(len(samples) == 2 and samples[0].text == argument and b.requests[-1] == (20, ROOT))
	rows = (b"ok 0", BEGIN, *PRIMARY, END, b"Echo:M20 "+argument, b"")
	require(uart == command+b"\r\n".join(rows) and not wire(b.m), uart)
	outputs_off(b)


def exercise(boards, fault):
	b, = boards
	m = b.m
	name = m.string(SELECTED)
	primary(boards, b"M20\n", b"")
	primary(boards, b"M20 Bench prints\n", b"Bench prints")
	idle(boards)
	root_names = (*PRIMARY[:2], *VISIBLE[:2])
	auxiliary(boards, ROOT, (BEGIN, *root_names, END))
	auxiliary(boards, FOLDER, (BEGIN, b"EMPTY", *VISIBLE, END))
	auxiliary(boards, EMPTY, (BEGIN, END))
	for path in (b"1:/Q5.CFG", b"1:/ABSENT", b"0:"):
		auxiliary(boards, path, (ERROR,))

	# Root stays cached. Fail the first directory block, the first FAT
	# read or the second directory block. A retry reads the whole folder.
	failed = len(b.served)+fault
	b.fault, b.failure = 2, failed
	partial = () if not fault else (b"EMPTY", *VISIBLE[:6])
	auxiliary(boards, FOLDER, (BEGIN, *partial, END, ERROR))
	require(b.served[failed] == 2 and b.disk.transfers[failed][-1])
	auxiliary(boards, FOLDER, (BEGIN, b"EMPTY", *VISIBLE, END))

	# The primary receiver ends a command at a colon. Retain the five
	# following bytes for the next iteration, outside this list request.
	primary(boards, b"M20 1:/ABC\n", b"1", left=5)
	require(m.string(SELECTED) == name and not m.read(FILE) and not m.read(LOCKS))
	require(b.disk.blocks == b.volume.blocks and not any(write for write, *_ in b.disk.transfers))
	b.check()
	return len(b.requests)


def verify(sections, entries):
	total = Counter()
	for fault, k in enumerate(FATS):
		fs, volume = card(sections, entries, k)
		boards = boot(sections, entries, volume)
		count = exercise(boards, fault)
		# Compare the actual frames above. Prove each sent spelling opens
		# the same file by reading its unique byte on the source volume.
		for i, name in enumerate(VISIBLE):
			require(fs.call(opened, FOLDER+b"/"+name) == 0)
			fs.read(bytes([i+1]))
			fs.close()
			total.update(reopened=1)
		require(fs.disks[0].blocks == volume.blocks)
		total.update(boots=1, requests=count, sdio=len(boards[0].served), faults=1,
			usable_names=len(VISIBLE))
	return dict(total)
