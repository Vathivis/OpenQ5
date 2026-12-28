"""Trace writer errors with either the original OpenQ5 policy or explicit retry sync."""
from collections import Counter

from machine import require
from sd_blocks import LOCKS, VOLUME
from sd_board_capture_drain import prepare
from sd_board_close_fault import CLOSE_ERROR, DATA, DIRTY, FIRST_ERROR, FLAGS, PATH, WINDOW, persisted, plan
from sd_board_irq import END
from sd_board_mount import Volume
from sd_board_resume import FAN
from sd_files import FILE, POSITION
from sd_main_loop import WRITING
from sd_provider_drain import RecordService, boot, readback
from sd_record_service import DRAIN_RECORD, MAIN_RECORD
from sd_scan import DEBUG, PENDING

ERROR = b"Error:SD recording failed\r\n"


class Recording(RecordService):
	def attach(self, *args):
		super().attach(*args)
		self.faults = []

	def fail(self, index):
		self.failure = len(self.served)+index
		self.faults.append(self.failure)
		self.fault = 2

	def check(self):
		if len(self.faults) < 2:
			return super().check()
		# The common IRQ checker expects one fault. Here the second
		# failure is scheduled on the next attempt to write the root.
		require(not self.pending and not self.suspended and not self.multi and not self.stop_status)
		require(not self.dma_done and not self.stops and self.visits["q5_sdio_irq"] == len(self.served))
		require([i for i, t in enumerate(self.disk.transfers) if t[-1]] == self.faults)
		require(self.served == [2 if i in self.faults else END for i in range(len(self.disk.transfers))])


def writer(sections, entries, volume, drain):
	b = Recording(sections, entries, bytes(2048), False)
	b.attach(volume, 2, volume.blocks, False)
	b.start(0x5c)
	b.m.write(DEBUG, 1, 1)
	if drain:
		prepare([b])
	else:
		b.send(b"M28 TEST.GCO\n")
	require(b.m.read(WRITING, 1) and b.m.read(FILE) == b.m.read(LOCKS) == VOLUME)
	require(b.m.read(LOCKS+10, 2) == 0x100 and not b.records)
	return b


def burst(b, drain):
	if drain:
		b.queue_serial(DATA+b"M29\n")
		b.drain(2)
		require(b.passes == [5, 5, 0, 0])
		answers = b.uart[-1]
	else:
		answers = b""
		for line in (*DATA.splitlines(keepends=True), b"M29\n"):
			b.send(line)
			answers += b.uart[-1]
	where = [s.where for s in b.samples if s.where in (DRAIN_RECORD, MAIN_RECORD)]
	require(where == [DRAIN_RECORD if drain else MAIN_RECORD]*3 and b.records == [0, 0, 1])
	require(not b.m.read(PENDING, 1) and not b.m.read(FAN, 1))
	require(answers.count(b"Echo:") == 6 and answers.count(b"ok 0\r\n") == 3)
	return answers


def retained(b):
	m = b.m
	require(m.read(WRITING, 1) == 1 and m.read(FILE) == m.read(LOCKS) == VOLUME)
	require(m.read(FLAGS, 1) & 0x80 and m.read(LOCKS+10, 2) == 0x100)
	require(m.read(POSITION) == m.read(FILE+12) == len(DATA) and not persisted(b))
	# A command sent before the next M29 must neither change the file
	# nor reach the normal dispatcher.
	writes, transfers = b.visits["q5_file_write"], len(b.served)
	b.send(b"M106 S98\n")
	require(b.uart[-1].count(ERROR) == 1 and not m.read(FAN, 1))
	require(m.read(WRITING, 1) == 1 and m.read(POSITION) == m.read(FILE+12) == len(DATA))
	require(b.visits["q5_file_write"] == writes and len(b.served) == transfers)


def retry_root(b, retry_sync, twice):
	m, v = b.m, b.volume
	require(m.read(DIRTY, 1) == 1 and m.read(VOLUME+0x30) == v.root)
	require(m.read(WINDOW+32+28) == len(DATA) and not m.read(FLAGS, 1) & 0x20)
	if twice:
		require(retry_sync)
		b.fail(0)
		b.send(b"M29\n")
		require(b.disk.transfers[b.failure:] == [(True, v.root, 1, True)])
		require(m.read(DIRTY, 1) == 1 and b.uart[-1].count(ERROR) == 1)
		retained(b)
	first = len(b.served)
	b.send(b"M29\n")
	after = b.disk.transfers[first:]
	if retry_sync:
		require([t for t in after if t[1] == v.root] == [(True, v.root, 1, False)], after)
		require(not m.read(DIRTY, 1) and persisted(b) == len(DATA))
	else:
		require(not after and m.read(DIRTY, 1) and not persisted(b))


def exercise(sections, entries, v, index, drain, retry_sync, twice=False):
	b = writer(sections, entries, v, drain)
	m = b.m
	b.fail(index)
	answers = burst(b, drain)
	require(b.disk.transfers[b.failure] == (*plan(v)[index], 1, True) and b.served[b.failure] == 2)
	require(answers.count(ERROR) == (3 if index in FIRST_ERROR else int(index in CLOSE_ERROR)))
	require(b.visits["q5_file_write"] == (1 if index in FIRST_ERROR else 2))
	if index in CLOSE_ERROR:
		retained(b)
		if index == 6:
			retry_root(b, retry_sync, twice)
		else:
			b.send(b"M29\n")
		# A successful close still reports that the upload failed.
		require(b.uart[-1].count(ERROR) == 1 and b.records[-1] == 1)
	require(not m.read(WRITING, 1) and not m.read(FILE) and not m.read(LOCKS))
	require(not m.read(FAN, 1) and not b.played and not m.read(PENDING, 1))
	require((b.disk.blocks[v.first] != b.disk.blocks[v.first+v.width]) == (index == 4))
	if index == 7:
		require(b.disk.blocks[v.base+1] == v.blocks[v.base+1])
	expected = [] if index in FIRST_ERROR or (index == 6 and not retry_sync) else DATA.splitlines()
	b.check()
	later = boot(sections, entries, v, dict(b.disk.blocks))
	size = readback(later, PATH, expected)
	require(size == persisted(b))
	later.check()
	if index == 6 and not retry_sync:
		# The unsaved window is still visible to a reader on the same board.
		require(readback(b, PATH, DATA.splitlines()) == len(DATA) and not persisted(b))
	b.send(b"M106 S74\n")
	require(m.read(FAN, 1) == 74 and ERROR not in b.uart[-1])
	b.check()
	return dict(boots=2, faults=len(b.faults), retries=b.records.count(1)-1, persisted_bytes=size,
		sdio=len(b.served)+len(later.served), drain=int(drain), main=int(not drain))


def check(sections, entries, *, retry_sync):
	total = Counter()
	for k in (1000, 5000, 90000):
		v = Volume(k, 1, 2048)
		for drain in (False, True):
			for index in range(len(plan(v))):
				total.update(exercise(sections, entries, v, index, drain, retry_sync))
			if retry_sync:
				total.update(exercise(sections, entries, v, 6, drain, retry_sync, twice=True))
	return dict(total)


def verify(sections, entries):
	return check(sections, entries, retry_sync=True)
