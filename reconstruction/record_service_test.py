"""Check the OpenQ5 writer through the normal serial and FAT paths from reset."""
from collections import Counter

from machine import require
from sd_blocks import LOCKS, VOLUME
from sd_board_capture import FINISH, feed, quiet, snapshot
from sd_board_capture_replay import command, replay, upload
from sd_board_mount import Volume
from sd_board_resume import FAN, JOB
from sd_files import FILE, POSITION
from sd_main_loop import WRITING
from sd_position import ACTIVE, OFFSET
from sd_provider_paths import ServiceBoard
from sd_record_service import MAIN_RECORD, record
from sd_scan import DEBUG


class Recorder(ServiceBoard):
	def record(self, u, pc, width, unused):
		# Observe the pending command. The service alone must do file I/O,
		# consume M29 and end the recording before the completion echo.
		self.samples.append(snapshot(self.m, MAIN_RECORD))
		self.records.append(record(self.m, MAIN_RECORD, False, pc))


def boot(sections, entries, volume, previous=None):
	image = bytes(previous.eeprom) if previous else bytes(2048)
	b = Recorder(sections, entries, image, False)
	b.attach(volume, 2, previous.disk.blocks if previous else volume.blocks, False)
	b.request = False
	b.start(0x5c)
	b.check()
	b.m.write(DEBUG, 1, 1)
	return [b]


def save(boards, data, expected, size):
	if len(data) >= 95:
		quiet(boards, data[:64], length=64)
		data = data[64:]
	samples, uart = feed(boards, data+b"\n")
	require([s.where for s in samples] == [MAIN_RECORD, FINISH], expected, uart)
	before, after = samples
	require(before.line == expected and before.buffer == after.buffer and before.slot == after.slot)
	require(before.writing and after.writing)
	b, = boards
	m = b.m
	require(not b.records[-1] and not m.read(FAN, 1) and not m.read(FILE+OFFSET))
	require(m.read(POSITION) == m.read(FILE+12) == size+len(expected)+1)
	return before


def exercise(sections, entries, volume):
	first = boot(sections, entries, volume)
	a, = first
	require(command(first, 28) == JOB)
	require(a.m.read(WRITING, 1) and a.m.read(FILE) == VOLUME and a.m.read(LOCKS+10, 2) == 0x100)
	saved = upload(first, save)
	length = sum(len(s.line)+1 for s in saved)
	require(length == 528 and not a.m.read(WRITING, 1) and not a.m.read(FILE) and not a.m.read(LOCKS))
	require(a.visits["q5_dispatch_command"] == 1 and a.visits["q5_file_write"] == len(saved))
	second = boot(sections, entries, volume, a)
	b, = second
	require(command(second, 32) == JOB)
	require(b.m.read(FILE+12) == length and not b.m.read(POSITION))
	replay(second, saved)
	# File input reaches EOF with a read lock. The delete service must
	# close that handle before unlink. The next open must fail.
	require(command(second, 30) == JOB)
	require(not b.m.read(FILE) and not b.m.read(LOCKS))
	_, response = feed(second, b"M32 PRINT.GCO\n")
	require(b"SD request failed" in response and not b.m.read(FILE+ACTIVE, 1))
	require(not b.m.read(FILE) and not b.m.read(LOCKS))
	b.check()
	return dict(starts=2, records=len(saved), replayed=len(b.played), bytes_saved=length,
		sdio=len(a.served)+len(b.served))


def verify(sections, entries):
	total = Counter()
	for clusters in (1000, 5000, 90000):
		total.update(exercise(sections, entries, Volume(clusters, 1, 2048)))
	return dict(total)
