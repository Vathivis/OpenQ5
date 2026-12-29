"""Stop a writer or reader without dispatching the rest of a serial upload."""
from machine import require
from rejected_upload_test import DISCARD, FAILED, Overlap
from sd_blocks import LOCKS, VOLUME
from sd_board_close_fault import DATA, PATH, persisted, plan
from sd_board_complete import foreground
from sd_board_mount import Volume
from sd_board_resume import FAN
from sd_board_retry_queue import enqueue
from sd_board_swap import card
from sd_files import FILE
from sd_main_loop import WRITING
from sd_position import ACTIVE
from sd_provider_drain import boot, readback
from sd_provider_record_errors import ERROR, retained, writer
from sd_provider_retry import FLAGS, STATUS


def finish(b):
	m = b.m
	dispatches = b.visits["q5_dispatch_command"]
	writes = b.visits["q5_file_write"]
	b.send(b"M106 S88\n")
	require(b.uart[-1].count(ERROR) == 1 and not m.read(FAN, 1))
	b.send(b"M29\n")
	require(b.uart[-1].count(ERROR) == 1 and not m.read(WRITING, 1))
	require(not m.read(FILE) and not m.read(LOCKS) and not m.read(FAN, 1))
	require(b.visits["q5_dispatch_command"] == dispatches and b.visits["q5_file_write"] == writes)
	b.send(b"M106 S31\n")
	require(m.read(FAN, 1) == 31 and ERROR not in b.uart[-1])
	b.check()


def stop_writer(sections, entries, volume, fail):
	b = writer(sections, entries, volume, False)
	m = b.m
	first = len(b.served)
	one, two = DATA.splitlines(keepends=True)
	b.send(one)
	enqueue([b], 1108)
	b.send(two)
	require(m.read(FLAGS, 1) == 4 and b.records == [0, 0])
	if fail:
		# Refuse the directory write during close, after the data and FAT.
		b.fail(plan(volume).index((True, volume.root), 2) - (len(b.served)-first))
	foreground([b], "Stop recording")
	require(not m.read(FLAGS, 1) and not m.read(STATUS, 1))
	if fail:
		require(b.uart[-1] == FAILED and b.disk.transfers[b.failure] == (True, volume.root, 1, True))
		retained(b)
	else:
		require(not b.uart[-1] and m.read(WRITING, 1) == DISCARD)
		require(not m.read(FILE) and not m.read(LOCKS))
	finish(b)
	require(persisted(b) == len(DATA) and not b.played)
	later = boot(sections, entries, volume, dict(b.disk.blocks))
	require(readback(later, PATH, DATA.splitlines()) == len(DATA))
	later.check()
	return len(b.served)+len(later.served)


def verify(sections, entries):
	sdio = stop_writer(sections, entries, Volume(1000, 1, 2048), False)
	sdio += stop_writer(sections, entries, Volume(90000, 1, 2048), True)
	# File M29 and Stop affect only the reader. A refused serial upload
	# still discards its own remaining lines through its own M29.
	v = card(b"M29\nM106 S66\n", clusters=5000)
	b = Overlap(sections, entries, bytes(2048), False)
	b.attach(v, 2, v.blocks, False)
	b.start(0x5c)
	m = b.m
	b.send(b"M32 PRINT.GCO\n")
	b.send(b"M28 UP.GCO\n")
	require(b.uart[-1].endswith(FAILED) and m.read(WRITING, 1) == DISCARD)
	foreground([b], "file M29")
	require([row for row, slot in b.played] == [b"M29"] and not b.records)
	require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.read(FILE+ACTIVE, 1))
	enqueue([b], 1108)
	b.send(b"M106 S88\n")
	require(b.uart[-1].endswith(ERROR) and m.read(FLAGS, 1) == 4)
	foreground([b], "Stop reader")
	require(not m.read(FILE) and not m.read(LOCKS) and not m.read(FILE+ACTIVE, 1))
	require(m.read(WRITING, 1) == DISCARD and not m.read(FAN, 1))
	finish(b)
	require(len(b.played) == 1 and b.disk.blocks == v.blocks)
	return dict(boots=5, stops=3, failed_close=1, sdio=sdio+len(b.served))
