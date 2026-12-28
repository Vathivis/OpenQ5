"""Replay a failed recording close with only the mapped FAT operations."""
from collections import Counter

from machine import require
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import BUFFER, DONE, call, scratch
from sd_board_capture_replay import open_job
from sd_board_mount import Volume, models
from sd_board_multi import mount
from sd_files import FILE, POSITION

PATH = b"1:/TEST.GCO"
DATA = b"M106 S31\nM106 S33\n"
FLAGS = FILE+6
DIRTY = VOLUME+4
WINDOW = VOLUME+0x34
FIRST_ERROR = (0, 1)
CLOSE_ERROR = (2, 3, 5, 6)


def plan(v):
	# A fresh short name uses the second slot in the root. The first
	# free cluster is 3 on FAT12/16 or 18 on this FAT32 fixture.
	sector = v.data+(16 if v.fat == 3 else 1)
	items = [(True, v.root), (False, v.first), (True, sector), (True, v.first),
		(True, v.first+v.width), (False, v.root), (True, v.root)]
	if v.fat == 3:
		items.append((True, v.base+1))
	return items


def persisted(b):
	entry = b.disk.blocks[b.volume.root][32:64]
	require(entry[:11] == b"TEST    GCO")
	return int.from_bytes(entry[28:32], "little")


def check_reader(boards, length):
	m = open_job(boards, PATH, 1)
	require(m.read(FILE+12) == length)
	with scratch(boards):
		for b in boards:
			b.m.write(BUFFER, b"\xcd"*(len(DATA)+1))
		call(boards, 0, "file_read", FILE, BUFFER, len(DATA)+1, DONE)
		require(m.read(DONE) == m.read(POSITION) == length)
		require(bytes(m.cpu.mem_read(BUFFER, length+1)) == DATA[:length]+b"\xcd")
		call(boards, 0, "file_close", FILE)
	require(not m.read(FILE) and not m.read(LOCKS))


def exercise(systems, volume, index):
	boards = mount(systems, volume, 2, False)
	m = open_job(boards, PATH, 10)
	steps = plan(volume)
	first = len(boards[0].served)
	for b in boards:
		b.failure = first+index
		b.fault = 2
	with scratch(boards):
		for i, line in enumerate(DATA.splitlines(keepends=True)):
			for b in boards:
				b.m.write(BUFFER, line)
			status = (1+i) if index in FIRST_ERROR else 0
			call(boards, status, "file_write", FILE, BUFFER, len(line), DONE)
			require(m.read(DONE) == (0 if status else len(line)))
			require(bool(m.read(FLAGS, 1) & 0x80) == bool(status))
		size = 0 if index in FIRST_ERROR else len(DATA)
		require(m.read(POSITION) == m.read(FILE+12) == size)
		call(boards, int(index in CLOSE_ERROR), "file_close", FILE)
		for b in boards:
			require(b.served[b.failure] == 2 and b.disk.transfers[b.failure] == (*steps[index], 1, True))
			require([t[:2] for t in b.disk.transfers[first:first+index+1]] == steps[:index+1])
		if index in CLOSE_ERROR:
			require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.read(LOCKS+10, 2) == 0x100)
			require(not m.read(FLAGS, 1) & 0x80)
			require(bool(m.read(FLAGS, 1) & 0x20) == (index != 6))
			before = len(boards[0].served)
			call(boards, 0, "file_close", FILE)
			require((len(boards[0].served) == before) == (index == 6))
		require(not m.read(FILE) and not m.read(LOCKS))
	for b in boards:
		require(persisted(b) == (0 if index == 6 else size))
		require((b.disk.blocks[volume.first] != b.disk.blocks[volume.first+volume.width]) == (index == 4))
		if index == 7:
			require(b.disk.blocks[volume.base+1] == volume.blocks[volume.base+1] and not m.read(DIRTY+1, 1))
	require(m.read(DIRTY, 1) == int(index == 6))
	# Hold the card snapshot before doing any more work on the original
	# board. A reset loses the cache. An ordinary open can still use it.
	after = mount(systems, volume, 2, False, old=boards)
	check_reader(after, 0 if index == 6 else size)
	if index == 6:
		require(m.read(VOLUME+0x30) == volume.root and m.read(WINDOW+32+28) == len(DATA))
		check_reader(boards, len(DATA))
		require(m.read(DIRTY, 1) and all(not persisted(b) for b in boards))
		with scratch(boards):
			call(boards, 0, "fat_sync", VOLUME)
		require(not m.read(DIRTY, 1) and all(persisted(b) == len(DATA) for b in boards))
	return dict(resets=2, commands=0, faults=1, retried=int(index in CLOSE_ERROR), dirty_root=int(index == 6),
		ignored=int(index in (4, 7)), sdio=len(boards[0].served)+len(after[0].served))


def verify(sections, entries, raw=None, offsets=None):
	total = Counter()
	systems = list(models(sections, entries, raw, offsets))
	for k in (1000, 5000, 90000):
		v = Volume(k, 1, 2048)
		for index in range(len(plan(v))):
			total.update(exercise(systems, v, index))
	return dict(total)
