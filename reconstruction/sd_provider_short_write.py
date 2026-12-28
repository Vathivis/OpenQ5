"""Observe a failed line at the last free cluster in the independent writer."""
from collections import Counter

from machine import require
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import BUFFER, DONE, call, scratch
from sd_board_capture_replay import open_job
from sd_board_close_fault import FLAGS, PATH, persisted
from sd_board_complete import foreground
from sd_board_resume import DONE as COMPLETE, FAN
from sd_board_short_write import COMMAND, packed, prefix
from sd_files import FILE, POSITION
from sd_main_loop import WRITING
from sd_position import ACTIVE, OFFSET
from sd_provider_drain import boot
from sd_provider_record_errors import ERROR


def record(b, lines, expected):
	m = b.m
	b.send(b"M28 "+PATH[3:]+b"\n")
	dispatches = b.visits["q5_dispatch_command"]
	for data in lines:
		b.send(data)
		require(ERROR not in b.uart[-1] and not m.read(FLAGS, 1) & 0x80)
	require(m.read(POSITION) == m.read(FILE+12) == sum(map(len, lines)))
	for data in (COMMAND, b"M106 S98\n"):
		b.send(data)
		require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.read(WRITING, 1) == 1)
		require(m.read(FLAGS, 1) & 0x80 and b.uart[-1].count(ERROR) == 1)
		require(not m.read(FAN, 1) and not b.played)
		require(b.visits["q5_file_write"] == len(lines)+1)
		require(m.read(POSITION) == m.read(FILE+12) == len(expected))
		require(b.visits["q5_dispatch_command"] == dispatches)
	b.send(b"M29\n")
	require(b.uart[-1].count(ERROR) == 1 and not m.read(FAN, 1) and not b.played)
	require(not m.read(FILE) and not m.read(LOCKS) and not m.read(WRITING, 1))
	require(b.visits["q5_dispatch_command"] == dispatches)
	require(m.read(POSITION) == m.read(FILE+12) == len(expected))
	require(b.records == [0]*(len(lines)+2)+[1] and not any(op[-1] for op in b.disk.transfers))
	require(persisted(b) == len(expected), persisted(b), len(expected))
	b.check()


def reopen(b, data):
	m = open_job([b], PATH, 1)
	with scratch([b]):
		require(m.read(FILE+12) == len(data))
		m.write(BUFFER, b"\xcd"*(len(data)+1))
		call([b], 0, "file_read", FILE, BUFFER, len(data)+1, DONE)
		require(m.read(DONE) == m.read(POSITION) == len(data))
		require(bytes(b.u.mem_read(BUFFER, len(data)+1)) == data+b"\xcd")
		call([b], 0, "file_close", FILE)
	require(not m.read(LOCKS) and not m.read(FILE))


def exercise(sections, entries, k, remaining, keep_partial):
	v = packed(k, int(remaining is not None))
	lines = [] if remaining is None else prefix(remaining)
	count = (remaining or 0) if keep_partial else 0
	data = b"".join(lines)+COMMAND[:count]
	b = boot(sections, entries, v)
	record(b, lines, data)
	n = boot(sections, entries, v, dict(b.disk.blocks))
	reopen(n, data)
	n.send(b"M32 "+PATH[3:]+b"\n")
	require(n.m.read(FILE+ACTIVE, 1) == 1)
	for index, row in enumerate(data.splitlines()):
		foreground([n], row)
		require(len(n.played) == index+1 and n.played[-1][0] == row and n.played[-1][1][89] == 1)
	require([item[0] for item in n.played] == data.splitlines())
	if not keep_partial and lines:
		require(n.played[-1][0] == lines[-1][:-1])
	foreground([n], "EOF")
	require(n.uart[-1] == COMPLETE and not n.m.read(FILE+ACTIVE, 1))
	require(n.m.read(FILE+OFFSET) == n.m.read(POSITION) == len(data))
	require(n.m.read(FAN, 1) == {0: 0, 7: 7, 8: 73}[count])
	require(n.disk.blocks == b.disk.blocks)
	n.check()
	return dict(boots=2, failed_lines=1, truncated_commands=int(count == 7),
		saved=len(data), commands=len(n.played), sdio=len(n.served)+len(b.served))


def check(sections, entries, *, keep_partial):
	total = Counter()
	for k in (1000, 5000, 66000):
		for remaining in (None, 0, 7, 8):
			total.update(exercise(sections, entries, k, remaining, keep_partial))
	return dict(total)


def verify(sections, entries):
	return check(sections, entries, keep_partial=False)
