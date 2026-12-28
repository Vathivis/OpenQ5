"""Drain M29 retries on a full card after the foreground rejected a short line."""
from collections import Counter

from machine import REGS, require
from sd_blocks import LOCKS, VOLUME
from sd_board_close_fault import DIRTY, FLAGS, PATH, persisted
from sd_board_complete import foreground
from sd_board_resume import DONE, FAN
from sd_board_short_write import COMMAND, packed, prefix
from sd_files import FILE, POSITION
from sd_main_loop import MOVES, WRITING
from sd_position import ACTIVE, OFFSET
from sd_provider_drain import boot
from sd_provider_record_errors import ERROR, writer
from sd_provider_short_write import reopen
from sd_record_service import DRAIN_RECORD, MAIN_RECORD
from sd_scan import PENDING


def pending(b, data):
	# Keep the timer schedule pending until the drain's receive pass.
	b.queue_serial(data)
	b.respond()
	b.run_to_poll(b.resume)
	require(b.m.read(MOVES) == 5 and not b.m.read(PENDING, 1))


def exercise(sections, entries, k, remaining):
	v = packed(k, 1)
	b = writer(sections, entries, v, True)
	m = b.m
	lines = prefix(remaining)
	data = b"".join(lines)
	for row in lines:
		pending(b, row)
		require(ERROR not in b.uart[-1])
	dispatches = b.visits["q5_dispatch_command"]
	pending(b, COMMAND)
	require(b.uart[-1].count(ERROR) == 1 and not m.read(FAN, 1))
	require(m.read(FLAGS, 1) & 0x80 and m.read(POSITION) == m.read(FILE+12) == len(data))
	roots = []

	def observe(u, pc, width, unused):
		if u.reg_read(REGS[2]) != v.root:
			return
		require(b.in_drain and m.read(WRITING, 1) and m.read(FILE) == m.read(LOCKS) == VOLUME)
		require(m.read(LOCKS+10, 2) == 0x100 and m.read(DIRTY, 1) == 1)
		require(m.read(POSITION) == m.read(FILE+12) == len(data))
		roots.append(len(b.served))
		if len(roots) <= 2:
			b.fail(0)

	b.at(entries["q5_disk_write"], observe)
	first = len(b.served)
	queue = b.queue_serial(b"M106 S96\nM29\nM106 S97\nM29\nM106 S98\nM29\n")
	b.drain(3)
	require(b.passes == [5, 5, 5, 0, 0, 0, 0] and not m.read(MOVES) and not m.read(PENDING, 1))
	require(m.read(queue+96) == m.read(queue+100))
	require(len(roots) == 3 and b.faults == roots[:2])
	writes = [op for op in b.disk.transfers[first:] if op[:2] == (True, v.root)]
	require(writes == [(True, v.root, 1, True)]*2+[(True, v.root, 1, False)])
	require(b.uart[-1].count(ERROR) == 6 and b.uart[-1].count(b"Echo:") == 12)
	require(b.records == [0]*7+[0, 1]*3 and not b.played)
	require([s.where for s in b.samples if s.where in (MAIN_RECORD, DRAIN_RECORD)] ==
		[MAIN_RECORD]*7+[DRAIN_RECORD]*6)
	require(b.visits["q5_file_write"] == 7 and b.visits["q5_dispatch_command"] == dispatches)
	require(not m.read(FILE) and not m.read(LOCKS) and not m.read(WRITING, 1) and not m.read(FAN, 1))
	require(not m.read(DIRTY, 1) and persisted(b) == len(data))
	# Storage outside the new length still contains the partial prefix.
	# A fresh file read must respect the directory size.
	sector = v.data+(2 if v.fat == 3 else 1)
	require(b.disk.blocks[sector] == data+COMMAND[:remaining])
	b.check()
	next_board = boot(sections, entries, v, dict(b.disk.blocks))
	reopen(next_board, data)
	next_board.send(b"M32 "+PATH[3:]+b"\n")
	for row in lines:
		foreground([next_board], row)
	require([p[0] for p in next_board.played] == data.splitlines())
	require(next_board.m.read(FILE+OFFSET) == next_board.m.read(POSITION) == len(data))
	foreground([next_board], "EOF after last complete line")
	require(next_board.uart[-1] == DONE and not next_board.m.read(FILE+ACTIVE, 1))
	require(len(next_board.played) == 6 and not next_board.m.read(FAN, 1))
	next_board.check()
	return dict(boots=2, failed_lines=1, root_faults=len(b.faults), retries=2, drain_calls=6,
		commands=len(next_board.played), saved=len(data), sdio=len(b.served)+len(next_board.served))


def verify(sections, entries):
	total = Counter()
	for k in (1000, 5000, 66000):
		for remaining in (7, 8):
			total.update(exercise(sections, entries, k, remaining))
	return dict(total)
