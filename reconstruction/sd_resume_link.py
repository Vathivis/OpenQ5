"""Read the recovery file, reopen the job, parse real records and seek on two DMA cards."""
from contextlib import contextmanager
from itertools import product
from struct import pack

import unicorn as uc
from unicorn import arm_const as arm

from machine import FLASH, require
from sd_blocks import LOCKS, VOLUME
from sd_files import FILE, POSITION
from sd_media import Session, direct
from sd_open import CFG, close, opened, read
from sd_position import ACTIVE, AXES, BED, FIRST, MOUNTED, OFFSET, RECORD, SECOND, floating, record
from sd_reads import BUF
from sd_reopen import SCREENS, SELECTED, screens
from sd_resume_file import EXAMPLE, HANDLE, PATH, SCALE, TOOL
from sd_scan import DEBUG, HEAD, LINE, PENDING, SLOT, output, text
from settings import MIRROR

RECOVERY = b"1:/REC.TXT"
CONSOLE, RX = 0x2000ba5c, 0x20007000
SKIP = b"G28\nG1 X12.5 Y-2\nM106 S70\n"
MOVE = b"G1 X37.25 Y-25.5 E2.0"
TRAILER = b"\nG1 X3 Y4 E5\n"
GOOD = (floating(37.25), floating(-25.5), floating(2))
OUTPUTS = ("buffer_write", "serial_byte")


@contextmanager
def mapped_input(pair):
	# A second unsuccessful read would leave the mapped application. All
	# records here are supplied by the card or the serial receive queue.
	def unexpected(cpu, pc, size, data):
		raise AssertionError("Unexpected external file request", hex(pc-FLASH))

	pc = FLASH+0x28ed2
	cpu = pair.original.cpu
	hook = cpu.hook_add(uc.UC_HOOK_CODE, unexpected, None, pc, pc)
	try:
		with pair.intercept(*SCREENS, *OUTPUTS, "nv_read", "nv_write"):
			yield
	finally:
		cpu.hook_del(hook)


def write_file(disk, path, data, create):
	pair = disk.pair
	require(disk.call(opened, path, mode=7 if create else 3) == 0)
	pair.write(BUF, data)
	require(disk.call(direct, "file_write", len(data)) == 0)
	disk.call(close)


def recovery_eeprom(pair):
	chips = {m: m.cpu.mem_read(MIRROR, 2048) for m in pair.machines}

	def write(m, addr, src, count, _):
		require(0x44c <= addr <= 0x49a and count in (1, 2, 4))
		value = bytes(m.cpu.mem_read(src, count))
		chips[m][addr:addr+count] = value
		m.events.append(("store", addr, value))

	def readback(m, addr, dst, count, _):
		require(count == 4 and addr in (0x461, 0x470))
		value = bytes(chips[m][addr:addr+count])
		m.write(dst, value)
		m.events.append(("load", addr, value))

	pair.mock("nv_write", write)
	pair.mock("nv_read", readback)
	return chips


def prepare(pair, clusters, kind, size, offset, lines, marker=0xa7, recovery=True, serial=b"", path=CFG):
	disk = Session(pair, kind, clusters, size, 2048)
	job = b"\n"*offset+lines
	write_file(disk, CFG, job, False)
	if recovery:
		info = EXAMPLE.replace(b"12345", str(offset).encode()).replace(b"-2.75", b"7.25")
		if size == 4:
			info = info.replace(b"C:1|", b"C:01|")
		write_file(disk, RECOVERY, info.ljust(100, b"\0"), True)
	pair.write(PATH, RECOVERY+b"\0")
	pair.write(FILE+MOUNTED, 1, 1)
	pair.write(TOOL, FIRST)
	pair.write(SCALE, floating(80))
	pair.write(CONSOLE+16, RX)
	pair.write(RX, serial.ljust(96, b"\0")+pack("<II", len(serial), 0))
	pair.write(HEAD, bytes(0x7c+92))
	record(pair, marker, offset, path=path)
	pair.write(DEBUG, kind & 1, 1)
	screens(pair)
	output(pair)
	chips = recovery_eeprom(pair)
	return disk, job, chips


def load(pair):
	pair.call("load_resume_file", limit=3000000)
	require(not pair.original.read(HANDLE) and not pair.original.read(LOCKS))


def reopen(pair):
	pair.call("resume_reopen", FILE, limit=5000000)


def restored(pair, disk, job, chips, screen):
	m = pair.original
	require(chips[m] == chips[pair.rewrite])
	require([e for e in m.events if e[0] == "screen"] == [("screen", screen, None)])
	require(m.string(SELECTED) == CFG and m.read(FILE+0x45c) == len(job))
	require(m.read(FILE) == VOLUME and m.read(LOCKS) == VOLUME)
	require(not m.read(FILE+ACTIVE, 1) and not m.read(PENDING, 1))
	require(m.cpu.reg_read(arm.UC_ARM_REG_PRIMASK) == 0)
	require(b"File selected" in text(m))
	require(disk.media[0].blocks == disk.media[1].blocks)


def matching(pair):
	for clusters, kind, size, offset, ending in product((1000, 5000, 90000), (0, 2), (1, 4),
			(0, 489, 511, 512, 2046), (b"\n", b"\r", b":")):
		lines = SKIP + b";a comment: X0 Y0 E0\n\n" + MOVE + ending + TRAILER
		disk, job, chips = prepare(pair, clusters, kind, size, offset, lines)
		disk.call(load)
		m = pair.original
		require(m.read(RECORD, 1) == 0xa8 and chips[m][0x44c] == 0xa8)
		require(m.read(FIRST, 1) == 1)
		disk.call(reopen)
		restored(pair, disk, job, chips, "menu_06")
		# Comments and empty records do not advance the last queued offset.
		restart = offset+len(SKIP)
		require(m.read(FILE+OFFSET) == m.read(POSITION) == restart)
		require(tuple(m.read(AXES+i) for i in (0, 4, 12)) == GOOD)
		require(m.read(AXES+8) == floating(7.25) and m.read(AXES+16) == floating(2700))
		require(m.read(FIRST+12) == floating(212) and m.read(SECOND+12) == floating(45))
		require(m.read(BED+12) == floating(56))
		require(not m.read(HEAD, 3) and not m.read(LINE, 96) and not m.read(SLOT, 92))
		disk.call(read, job[restart:], 1024)
		disk.call(close)
		require(not m.read(LOCKS))


def endings(pair):
	for clusters, offset, path in product((1000, 5000, 90000), (0, 507, 1024),
			("saved", "serial", "incomplete", "threshold", "no newline", "fields")):
		lines = SKIP + {
			"saved": MOVE, "serial": MOVE, "incomplete": b"G1 Y1 E2\n",
			"threshold": b"G1 X100000000 Y1 E1\n", "no newline": MOVE,
			"fields": b"M106 X37.25 Y-25.5 E2\n"
		}[path]
		serial = b"G1 X11 Y-12 E6\n" if path == "serial" else b""
		disk, job, chips = prepare(pair, clusters, 2, 1, offset, lines, recovery=path != "saved", serial=serial)
		disk.call(load)
		m = pair.original
		require(m.read(RECORD, 1) == (0xa7 if path == "saved" else 0xa8))
		disk.call(reopen)
		finished = path in ("threshold", "incomplete")
		restored(pair, disk, job, chips, "menu_01" if finished else "menu_06")
		if finished:
			require(b"Done printing file" in text(m) and m.read(RECORD, 1) == chips[m][0x44c] == 0xa9)
			require(m.read(POSITION) == len(job))
			disk.call(close)
			require(disk.call(opened, RECOVERY) == 4)
			continue
		restart = offset if path in ("saved", "serial") else offset+len(SKIP)
		require(m.read(POSITION) == m.read(FILE+OFFSET) == restart)
		values = (4, 5, 7) if path == "saved" else tuple(map(floating, (11, -12, 6))) if serial else GOOD
		require(tuple(m.read(AXES+i) for i in (0, 4, 12)) == values)
		disk.call(read, job[restart:], 1024)
		disk.call(close)


def unavailable(pair):
	for clusters, state in product((1000, 5000, 90000), ("removed", "busy", "unmounted")):
		path = b"1:/MISSING.GCO" if state == "removed" else CFG
		disk, _, chips = prepare(pair, clusters, 2, 1, 0, SKIP+MOVE, path=path)
		disk.call(load)
		pair.write(FILE+ACTIVE, int(state == "busy"), 1)
		pair.write(FILE+MOUNTED, int(state != "unmounted"), 1)
		disk.call(reopen)
		m = pair.original
		require(m.read(RECORD, 1) == chips[m][0x44c] == 0xa8)
		require(m.string(SELECTED) == path and not m.read(LOCKS))
		require(m.events[-1] == ("screen", "dialog_screen", 2))
		require((b"file.open failed" in text(m)) == (state == "removed"))


def verify(pair):
	with mapped_input(pair):
		matching(pair)
		endings(pair)
		unavailable(pair)
