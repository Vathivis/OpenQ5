"""Check the exact card state after each transfer of a truncate-open."""
from collections import Counter

from machine import require
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import BUFFER, DONE, SOURCE, call, scratch
from sd_board_capture_replay import open_job
from sd_board_close_fault import DIRTY
from sd_board_mount import models
from sd_board_multi import mount
from sd_board_resume import JOB
from sd_board_swap import ORIGINAL, card
from sd_files import FILE, POSITION, link

CASES = (None, 0, 1, 2, 3, 4, 5)
FAILED = (0, 1, 2, 3, 5)


def begin(boards, index):
	v = boards[0].volume
	with scratch(boards):
		call(boards, {1: 0xfff, 2: 0xffff, 3: 0xfffffff}[v.fat], "fat_get", VOLUME, 5)
	mark = len(boards[0].served)
	for b in boards:
		if index is not None:
			b.failure, b.fault = mark+index, 2
	return mark


def check_attempt(b, mark, index):
	v = b.volume
	ops = [(False, v.root), (True, v.root), (False, v.first), (True, v.first),
		(True, v.first+v.width), (False, v.root)]
	if index in FAILED:
		ops = ops[:index+1]
	trace = [(w, sector, 1, i == index) for i, (w, sector) in enumerate(ops)]
	require(b.disk.transfers[mark:] == trace, index, b.disk.transfers[mark:], trace)
	require(b.m.read(DIRTY, 1) == int(index in (1, 3)))
	if index is not None:
		require(b.served[mark+index] == 2)
	expected = dict(v.blocks)
	if index not in (0, 1):
		root = bytearray(expected[v.root])
		root[43] = 0
		root[58:64] = bytes(6)
		expected[v.root] = bytes(root)
	if index in (None, 4, 5):
		fat = bytearray(expected[v.first])
		link(fat, v.fat, 5, 0)
		expected[v.first] = bytes(fat)
		if index != 4:
			expected[v.first+v.width] = bytes(fat)
	require(b.disk.blocks == expected, index, [n for n in expected if b.disk.blocks.get(n) != expected[n]])
	if index in FAILED:
		require(not b.m.read(FILE) and not b.m.read(LOCKS))
	else:
		require(b.m.read(FILE) == b.m.read(LOCKS) == VOLUME and b.m.read(LOCKS+10, 2) == 0x100)
		require(not b.m.read(POSITION) and not b.m.read(FILE+12))


def exercise(systems, k, index):
	v = card(ORIGINAL, clusters=k)
	boards = mount(systems, v, 2, False)
	mark = begin(boards, index)
	with scratch(boards):
		for b in boards:
			b.m.write(SOURCE, JOB+b"\0")
		call(boards, int(index in FAILED), "file_open", FILE, SOURCE, 10)
	for b in boards:
		check_attempt(b, mark, index)
	# Reset without a close or a sync, even on the two successful opens.
	fresh = mount(systems, v, 2, False, old=boards)
	m = open_job(fresh, JOB, 1)
	data = ORIGINAL if index in (0, 1) else b""
	with scratch(fresh):
		for b in fresh:
			b.m.write(BUFFER, b"\xcd"*(len(ORIGINAL)+1))
		call(fresh, 0, "file_read", FILE, BUFFER, len(ORIGINAL)+1, DONE)
		require(m.read(DONE) == m.read(POSITION) == m.read(FILE+12) == len(data))
		require(bytes(m.cpu.mem_read(BUFFER, len(data)+1)) == data+b"\xcd")
		call(fresh, 0, "file_close", FILE)
	require(not m.read(FILE) and not m.read(LOCKS))
	for before, after in zip(boards, fresh, strict=True):
		require(before.disk.blocks == after.disk.blocks)
	return dict(boots=2, faults=int(index is not None), refused=int(index in FAILED),
		retained=int(bool(data)), empty=int(not data), mirror=int(index == 4),
		sdio=len(boards[0].served)+len(fresh[0].served))


def verify(sections, entries, raw=None, offsets=None):
	systems = list(models(sections, entries, raw, offsets))
	total = Counter()
	for k in (1000, 5000, 90000):
		for index in CASES:
			total.update(exercise(systems, k, index))
	return dict(total)
