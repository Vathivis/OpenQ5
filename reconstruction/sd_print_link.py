"""Follow the mapped loop from an SD command read through job completion."""
from contextlib import contextmanager
from itertools import product

from machine import require
from sd_blocks import LOCKS, VOLUME
from sd_files import FILE, POSITION
from sd_loop_queue import BUFFER, PROBE_CURSOR, pending
from sd_main_loop import (PAUSED, SAVED_Z, SERVICES, WRITING, boundaries, run,
	section, setup)
from sd_open import CFG, SECOND as OTHER_FILE, close, opened
from sd_position import ACTIVE, CONFIG, CURRENT, OFFSET, RECORD
from sd_print_inputs import STATE, UI
from sd_reopen import SCREENS, SELECTED
from sd_resume_link import (GOOD, MOVE, RECOVERY, SKIP, load, mapped_input,
	prepare, reopen, restored)
from sd_scan import DEBUG, HEAD, PENDING, SLOT, text
from sd_streams import seek

LINKED = tuple(name for name in SERVICES if name not in ("receive_commands", *SCREENS))
NOTICE = b"M117 First layer"
SPEED = b"M106 S73"


@contextmanager
def main_section(pair):
	# The earlier request at 0x10478 supplies no input or return. Each
	# comparison starts in the application and ends before the next BL
	# outside the application. File retries are unexpected in this suite.
	with mapped_input(pair), pair.intercept(*LINKED), boundaries(pair) as hits:
		with section(pair, 0x1047c, "loop_after_scan") as view:
			yield view, hits


def initialize(pair, clusters, kind, size, offset, lines, resume=False, recovery=True):
	disk, job, chips = prepare(pair, clusters, kind, size, offset, lines, recovery=recovery)
	m = pair.original
	if resume:
		disk.call(load)
		disk.call(reopen)
		restored(pair, disk, job, chips, "menu_06")
	else:
		require(disk.call(opened) == 0)
		disk.call(seek, offset)
		pair.write(FILE+OFFSET, offset)
		pair.write(FILE+0x45c, len(job))
		pair.write(SELECTED, CFG+b"\0")
	require(m.read(FILE+12) == len(job) and m.read(POSITION) == m.read(FILE+OFFSET))
	setup(pair, False)
	for machine in pair.machines:
		del machine.handlers["q5_receive_commands"]
	pair.write(HEAD+6, 0xff, 1)
	pair.write(STATE, 1, 1)
	pair.write(SAVED_Z, m.read(CURRENT+8))
	pair.write(DEBUG, int(kind != 0), 1)
	pair.write(UI+0x1d8, 1, 1)
	pair.write(CONFIG+0xf8, int(size == 1), 1)
	return disk, job, chips


def advance(disk, view, hits, stop=0):
	require(disk.pair.machines == view.machines)
	disk.call(lambda pair: run(view, hits, stop))
	m = view.original
	require(("receive_commands",) not in m.events)
	require(m.read(PENDING, 1) == int(bool(stop)))
	require(m.read(FILE) == VOLUME and m.read(LOCKS) == VOLUME)
	require(m.read(POSITION) == m.read(FILE+OFFSET))
	require(m.events.count(("transfer_poll",)) == int(not stop))
	return m


def complete(disk, view, hits, chips, job, *, locked=False):
	m = view.original
	enabled = m.read(CONFIG+0xf8, 1)
	if locked:
		require(disk.call(opened, RECOVERY, file=OTHER_FILE) == 0)
	advance(disk, view, hits)
	require(m.read(FILE+OFFSET) == len(job) and not m.read(FILE+ACTIVE, 1))
	require(not m.read(HEAD+2, 2) and not m.read(STATE, 1))
	require(m.read(RECORD, 1) == chips[m][0x44c] == 0xa9 and chips[m] == chips[view.rewrite])
	require([e for e in m.events if e[0] == "store"] == [("store", 0x44c, b"\xa9")])
	require(b"Done printing file" in text(m) and b"mks Done" in text(m))
	require(not m.read(CONFIG+0xf8, 1) and not m.read(UI+0x1d8, 1))
	require(m.events.count(("write", 0x40010814, 4, 8)) == enabled)
	advance(disk, view, hits)
	require(b"Done printing file" not in text(m) and not any(e[0] == "store" for e in m.events))
	if locked:
		disk.call(close, OTHER_FILE)
	disk.call(close)
	require(disk.call(opened, RECOVERY) == (0 if locked else 4))
	if locked:
		disk.call(close)
	require(not m.read(LOCKS))


def mixed(pair, view, hits):
	for clusters, kind, size, offset, delimiter, resume in product((1000, 5000, 90000),
			(0, 2), (1, 4), (0, 489, 511, 2047), (b"\n", b"\r", b":"), (False, True)):
		prefix = SKIP if resume else b""
		ignored = b";layer:ignored\r\n"
		lines = prefix+MOVE+delimiter+ignored+SPEED+delimiter+NOTICE+delimiter+b"T1\nG28"
		disk, job, chips = initialize(pair, clusters, kind, size, offset, lines, resume)
		cursor = offset+len(prefix)
		require(pair.original.read(POSITION) == cursor)
		for cmd, consumed in ((MOVE, MOVE+delimiter), (SPEED, ignored+SPEED+delimiter),
				(NOTICE, NOTICE+delimiter), (b"T1", b"T1\n"), (b"G28", b"G28")):
			cursor += len(consumed)
			m = advance(disk, view, hits)
			require(m.read(POSITION) == cursor and m.read(FILE+ACTIVE, 1) == 1)
			require(m.read(SLOT+0x59, 1) == 1 and not m.read(HEAD+2, 2))
			require(text(m).count(b"Echo:") == int(kind != 0))
			require(b"Done printing file" not in text(m))
			if cmd == b"T1":
				require(("select_extruder", 1) in m.events)
			elif cmd.startswith(b"G"):
				require(("dispatch_g", SLOT) in m.events and m.read(SLOT+8, 2) == int(cmd.split()[0][1:]))
				if cmd == MOVE:
					require(tuple(m.read(SLOT+i) for i in (12, 16, 24)) == GOOD)
			else:
				require(("dispatch_m", SLOT) in m.events and m.read(SLOT+6, 2) == int(cmd.split()[0][1:]))
				if cmd == SPEED:
					require(m.read(SLOT+32) == 73)
				else:
					require(m.string(m.read(SLOT+84)) == b"First layer")
		complete(disk, view, hits, chips, job)


def priorities(pair, view, hits):
	for clusters, source in product((1000, 5000, 90000),
			("script", "pending", "paused", "one", "record", "end", "locked")):
		first = b"M29" if source == "end" else MOVE
		lines = first+b"\n"+NOTICE+b"\n"+SPEED+b"\n"
		disk, job, chips = initialize(pair, clusters, 2, 1, 507, lines, recovery=source == "locked")
		if source == "script":
			pair.write(PROBE_CURSOR, BUFFER+160)
			pair.write(BUFFER, b"M105;\0")
			m = advance(disk, view, hits)
			require(not pending(m) and m.read(POSITION) == 507)
			require(("dispatch_m", SLOT) in m.events and m.read(SLOT+6, 2) == 105)
			require(not m.read(SLOT+0x59, 1))
		elif source == "pending":
			pair.write(PENDING, 1, 1)
			pair.write(SLOT, 2, 2)
			pair.write(SLOT+6, 105, 2)
			m = advance(disk, view, hits)
			require(m.read(POSITION) == 507 and ("dispatch_m", SLOT) in m.events)
		elif source == "paused":
			pair.write(PAUSED, 1, 1)
			pair.write(0x20002894, 1)
			m = advance(disk, view, hits)
			require(m.read(POSITION) == 507 and b"busy:paused" in text(m))
			pair.write(PAUSED, 0, 1)
		elif source == "one":
			pair.write(FILE+ACTIVE, 2, 1)
		elif source in ("record", "end"):
			pair.write(WRITING, 1, 1)
			m = advance(disk, view, hits, 2 if source == "end" else 1)
			require(m.read(POSITION) == 507+len(first)+1)
			require(not any(e[0] in ("dispatch_g", "dispatch_m") for e in m.events))
			disk.call(close)
			continue
		m = advance(disk, view, hits)
		require(m.read(POSITION) == 507+len(first)+1 and ("dispatch_g", SLOT) in m.events)
		if source == "one":
			require(not m.read(FILE+ACTIVE, 1) and m.read(RECORD, 1) != 0xa9)
			advance(disk, view, hits)
			require(m.read(POSITION) == 507+len(first)+1 and ("dispatch_m", SLOT) not in m.events)
			disk.call(close)
			continue
		for number in (117, 106):
			advance(disk, view, hits)
			require(m.read(SLOT+6, 2) == number and ("dispatch_m", SLOT) in m.events)
		complete(disk, view, hits, chips, job, locked=source == "locked")


def verify(pair):
	with main_section(pair) as (view, hits):
		mixed(pair, view, hits)
		priorities(pair, view, hits)
