"""Reopen a saved file and exercise each print recovery destination."""
from itertools import product
from random import Random

from machine import require
from sd_blocks import LOCKS, VOLUME
from sd_files import FILE, FLAGS, POSITION
from sd_media import Session, direct
from sd_open import CFG, SAMPLE, opened, read, close
from sd_position import ACTIVE, MOUNTED, OFFSET, AXES, FIRST, RECORD, floating, record
from sd_reads import BUF
from sd_scan import CHANNELS, BUFFERED, GOOD, receiver, text

ALT = 0x20006800
SELECTED = 0x20002268
MENU = 0x2000c1c0
STATUS = FILE+0x944
SCREENS = ("menu_01", "menu_06", "dialog_screen")


def screens(pair):
	def display(which):
		def call(m, arg, *_):
			require(m.read(MENU+50, 1) == 0)
			require(m.cpu.mem_read(MENU, 50) == bytes([3 if which == "menu_06" else 1])+bytes(49))
			m.events.append(("screen", which, arg if which == "dialog_screen" else None))
		return call

	for name in SCREENS:
		pair.mock(name, display(name))


def reopen(pair, job, screen, *, marker=0, offset=0, path=CFG, script=(), buffered=0, disk=None, fail=None,
		message=None, tools=2, heated=1):
	pair.write(SELECTED, b"\x7f"*32+b"\0")
	pair.write(MENU, b"\xfe"*51)
	pair.write(STATUS, 79, 1)
	pair.write(BUFFERED, buffered, 1)
	record(pair, marker, offset, path=path, tools=tools, heated=heated)
	seen = receiver(pair, script, job)
	screens(pair)

	def perform(pair):
		return pair.call("resume_reopen", job, limit=2000000)

	if disk is None:
		perform(pair)
	else:
		disk.call(perform, fail=fail)
	m = pair.original
	require(all(n == len(script) for n in seen.values()))
	require(m.cpu.mem_read(SELECTED, 32) == m.cpu.mem_read(RECORD+40, 32))
	require(m.read(job+0x940) == job+0x8f0)
	require(m.read(STATUS, 1) == (4 if screen == "menu_06" else 79))
	require(m.events[-1] == ("screen", screen, 2 if screen == "dialog_screen" else None))
	require(sum(e[0] == "screen" for e in m.events) == 1)
	ending = b"\n" if buffered else b"\r\n"
	if message is None:
		message = b" Size:"+str(m.read(FILE+12)).encode()+ending+b"File selected"+ending
	elif message:
		message += ending
	require(text(m) == message, text(m), message)


def rejected(pair):
	for job, active, mounted, buffered in product((FILE, ALT), (0, 1, 2, 255), (0, 1, 2, 255), (0, 1)):
		pair.reset()
		pair.write(job+ACTIVE, active, 1)
		pair.write(job+MOUNTED, mounted, 1)
		reopen(pair, job, "dialog_screen", message=b"file.open failed" if not active and mounted else b"",
			buffered=buffered, path=CFG+b"\0"+b"!"*22)
		require(pair.original.read(job+ACTIVE, 1) == active)
	for kind, path in product((0, 2), (b"", b"2:/Q5.CFG", b"1:/MISSING.GCO", b"1:/"+b"X"*29)):
		s = Session(pair, kind, 5000, 1, 0)
		pair.write(FILE+MOUNTED, 1, 1)
		reopen(pair, FILE, "dialog_screen", message=b"file.open failed", disk=s, path=path)
		require(not pair.original.read(LOCKS))


def restore(pair):
	for clusters, kind, job, offset, buffered in product((1000, 5000, 90000), (0, 2), (FILE, ALT),
			(0, 5, len(SAMPLE), 512, 0xffffffff), (0, 1)):
		s = Session(pair, kind, clusters, 2, 2048)
		pair.write(job+MOUNTED, 1, 1)
		require(s.call(opened, file=job) == 0)
		if job != FILE:
			pair.write(FILE+12, 0x87654321)
		reopen(pair, job, "menu_06", offset=offset, disk=s, buffered=buffered, tools=1+int(buffered),
			heated=int(offset < 512))
		m = pair.original
		require(m.read(job) == VOLUME and m.read(job+OFFSET) == offset)
		require(m.read(job+0x45c) == len(SAMPLE) and m.read(job+8) == min(offset, len(SAMPLE)))
		require(m.read(FIRST+12) == floating(202))
		require(m.read(LOCKS) == VOLUME)
		s.call(read, SAMPLE[offset:], 4096, file=job)
		s.call(close, job)
		require(not m.read(LOCKS))


def scan(pair):
	for clusters, size, offset, found in product((1000, 5000, 90000), (1, 4), (0, 511, 512, 1600), (False, True)):
		s = Session(pair, 2, clusters, size, 0)
		content = Random(offset).randbytes(3011)
		require(s.call(opened, mode=3) == 0)
		pair.write(BUF, content)
		require(s.call(direct, "file_write", len(content)) == 0)
		pair.write(FILE+MOUNTED, 1, 1)
		script = [(offset+9, None, 1), (offset+21, (None, 0, 0), 1), (offset+47, GOOD if found else None, 0)]
		reopen(pair, FILE, "menu_06" if found else "menu_01", marker=0xa8, offset=offset, script=script,
			buffered=int(found), disk=s)
		m = pair.original
		require(m.read(FILE+OFFSET) == offset+(21 if found else 47))
		require(m.read(POSITION) == offset+(21 if found else 0))
		require(m.read(AXES) == (GOOD[0] if found else 4))
		if found:
			require(s.call(direct, "file_read", 97) == 0)
			require(m.cpu.mem_read(BUF, 97) == content[offset+21:offset+118])
		s.call(close)


def failed_io(pair):
	for clusters, size in product((1000, 5000, 90000), (1, 4)):
		s = Session(pair, 2, clusters, size, 0)
		pair.write(FILE+MOUNTED, 1, 1)
		sector = s.data+(size if clusters == 90000 else 0)
		reopen(pair, FILE, "menu_06", offset=7, disk=s, fail=(False, sector))
		require(pair.original.read(FLAGS, 1) & 128)
		s.call(close)
		pair.write(VOLUME+48, 0)
		root = s.data if clusters == 90000 else s.data-2
		reopen(pair, FILE, "dialog_screen", disk=s, fail=(False, root), message=b"file.open failed")
		require(not pair.original.read(FILE))
		require(s.call(opened, mode=3) == 0)
		pair.write(BUF, b"TEST")
		require(s.call(direct, "file_write", 4) == 0)
		reopen(pair, FILE, "dialog_screen", disk=s, fail=(True, sector), message=b"file.open failed")
		require(pair.original.read(LOCKS) == VOLUME and not pair.original.read(FILE))
		require(s.media[0].blocks[sector].startswith(SAMPLE))


def verify(pair):
	with pair.intercept(*CHANNELS, *SCREENS):
		rejected(pair)
		restore(pair)
		scan(pair)
		failed_io(pair)
