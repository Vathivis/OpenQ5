"""Compare FAT directory metadata, iteration, rewind and error returns."""
from itertools import product
from random import Random
from struct import pack

import machine
from machine import require
from sd_blocks import DIR, VOLUME, WINDOW, header, intercept
from sd_files import link
from sd_names import NAME_SERVICES, LONG, PATH, conversion, directory, long_entries, short_entry
from sd_allocation import END, sectors
from sd_open import SAMPLE, boot_volume, prepare, opened, read, close

INFO, NAME = 0x20004000, 0x20004100
TRASH = b"\xe5"+bytes(31)
ALIAS = b"LONGNA~1GCO"


def destination(pair, capacity=512, name=NAME):
	pair.write(INFO, b"\xcd"*24+pack("<II", name, capacity))
	pair.write(NAME, b"\x7d"*520)


def opendir(pair, path=b"1:/", obj=DIR):
	pair.write(PATH, path+b"\0")
	return pair.call("directory_open", obj, PATH, results=1, limit=2000000)


def readdir(pair, info=INFO, obj=DIR):
	return pair.call("directory_read", obj, info, results=1, limit=2000000)


def call_frames(pair):
	old = machine.SP
	try:
		for shift in (0, 0x158):
			machine.SP = old-shift
			prepare(pair, header(), {74: bytes(512)})
			pair.write(DIR, directory())
			destination(pair)
			require(opendir(pair) == 0)
			require(pair.original.read(DIR+24) == machine.SP-48)
			require(readdir(pair) == 0)
			require(pair.original.read(DIR+24) == machine.SP-56)
			pair.call("fat_file_info", DIR, INFO)
	finally:
		machine.SP = old


def metadata(pair):
	rng = Random(0xae94)
	pair.write(DIR, directory())
	pair.write(VOLUME, header())
	pair.write(LONG, "ONE 中\0".encode("utf-16le"))
	for alias, flags in product((b"Q5      CFG", b"FIRMWAREBIN", b"A B  CD X Y", b" " * 11,
			b"\x05CD\x05\x85ABCZ\x05A", b"FILE       "), (0, 8, 16, 24, 255)):
		entry = bytearray(short_entry(alias, 2, 0x87654321, 0xa2))
		entry[12] = flags
		entry[22:26] = b"\x99\x88\x77\x66"
		pair.write(WINDOW+32, bytes(entry))
		destination(pair)
		pair.call("fat_file_info", DIR, INFO)
		require(pair.original.read(INFO, 9) == 0xa28899667787654321)
		require(pair.original.string(NAME) == b"ONE \x81@")
	for text, limit, dest in product(("", "ABC", "A中", "ABC中DEF", "A\u0600B", "x"*254),
			(0, 1, 2, 3, 4, 5, 6, 8, 10, 254, 255, 512), (0, NAME)):
		pair.write(LONG, (text+"\0").encode("utf-16le"))
		destination(pair, limit, dest)
		pair.call("fat_file_info", DIR, INFO)
		if not dest or not limit:
			require(pair.original.read(NAME, 1) == 0x7d)
	for i in range(256):
		pair.write(WINDOW+32, bytes([i])+rng.randbytes(31))
		pair.write(DIR+16, i % 23)
		pair.write(DIR+32, 0xffff if i % 5 else 0, 2)
		destination(pair, 20)
		pair.call("fat_file_info", DIR, INFO)


def validity(pair):
	require(opendir(pair, obj=0) == 9)
	require(readdir(pair, obj=0) == 9)
	for field, value, size, error in ((DIR, 0, 4, 9), (VOLUME, 0, 1, 9),
			(DIR+4, 9, 2, 9), (VOLUME+1, 0, 1, 3), (DIR+8, 1, 4, 2),
			(DIR+8, 4096, 4, 2), (VOLUME+8, 0, 2, 2)):
		pair.write(DIR, directory())
		pair.write(VOLUME, header())
		pair.write(field, value, size)
		require(readdir(pair, 0) == error)
		if error != 2:
			require(readdir(pair) == error)
	for path, error in ((b"2:/", 11), (b"/", 12), (b"0:", 12), (b"1:/MISSING", 5),
			(b"1:/BAD?", 6), (b"1:/Q5.CFG", 5), (b"1:/Q5.CFG/A", 5)):
		prepare(pair, header(), {74: short_entry(b"Q5      CFG").ljust(512, b"\0")})
		require(opendir(pair, path) == error, path)
		require(not pair.original.read(DIR))
	for cluster in (0, 1, 2, 4095, 4096, 0x10007):
		for kind in (1, 2, 3):
			lba = 74 if kind != 3 else 76
			prepare(pair, header(kind), {lba: short_entry(b"DIRECT     ", cluster, 0, 16).ljust(512, b"\0")})
			if kind == 3:
				pair.write(VOLUME+40, 2)
			n = cluster if kind == 3 else cluster & 65535
			require(opendir(pair, b"1:/DIRECT") == (2 if n == 1 or n >= 4096 else 0))
			require(pair.original.read(DIR+8) == n)


def mounting(pair):
	for n, size, copies, partition in product((4000, 4086, 65525, 65526), (1, 4), (1, 2), (0, 256)):
		kind, blocks = boot_volume(n, size=size, copies=copies, partition=partition)
		prepare(pair, bytes(52), blocks)
		pair.write(DIR, b"\xcd"*36)
		destination(pair)
		require(opendir(pair) == 0)
		require(pair.original.read(VOLUME, 1) == kind)
		require(readdir(pair) == 0 and pair.original.string(INFO+9) == b"Q5.CFG")
		require(readdir(pair) == 0 and not pair.original.string(INFO+9))
		require(readdir(pair, 0) == 0)
		require(readdir(pair) == 0 and pair.original.string(INFO+9) == b"Q5.CFG")
		require(opened(pair, b"1:/"+pair.original.string(INFO+9)) == 0)
		read(pair, SAMPLE, 64)
		close(pair)
	for n in (1000, 5000, 72000):
		_, blocks = boot_volume(n, partition=63)
		for offset in (11, 13, 14, 16, 17, 510, 54 if n < 72000 else 82):
			bad = bytearray(blocks[63])
			bad[offset] = 0 if offset == 14 else bad[offset] ^ 0x7f
			prepare(pair, bytes(52), {**blocks, 63: bytes(bad)})
			require(opendir(pair) == 13, n, offset)
		for bad in (0, 63):
			prepare(pair, bytes(52), blocks, fail=("read", bad))
			require(opendir(pair) == 1)


def listing(pair):
	for kind, cluster, gap in product((1, 2, 3), (2, 341), (0, 8, 15)):
		root = 74 if kind != 3 else 77
		fat = bytearray(2048)
		link(fat, kind, cluster, 12)
		link(fat, kind, 12, END)
		skip = short_entry(b".          ", attr=16)+short_entry(b"..         ", attr=16)
		skip += short_entry(b"VOL        ", attr=8)+TRASH
		name = "Project 中 models.gco"
		record = long_entries(name, ALIAS)+short_entry(ALIAS, 13, len(SAMPLE))
		folder = long_entries("Print Queue", b"PRINTQ~1   ")+short_entry(b"PRINTQ~1   ", cluster, 0, 16)
		contents = (skip+TRASH*gap+record+short_entry(b"MORE       ", 0, 0, 16)).ljust(1024, b"\0")
		blocks = {root: folder.ljust(512, b"\0"), 76+cluster-2: contents[:512], 86: contents[512:],
			87: SAMPLE.ljust(512, b"\0"), **sectors(fat, 10)}
		prepare(pair, header(kind, entries=4000), blocks)
		if kind == 3:
			pair.write(VOLUME+40, 3)
		require(opendir(pair, b"1:/Print Queue") == 0)
		destination(pair)
		require(readdir(pair) == 0)
		require(pair.original.string(INFO+9) == b"LONGNA~1.GCO")
		require(pair.original.string(NAME) == b"Project \x81@ models.gco")
		require(opened(pair, b"1:/Print Queue/"+pair.original.string(NAME)) == 0)
		read(pair, SAMPLE, 64)
		close(pair)
		require(readdir(pair) == 0 and pair.original.string(INFO+9) == b"MORE")
		require(not pair.original.string(NAME) and pair.original.read(INFO+8, 1) == 16)
		for _ in range(2):
			require(readdir(pair) == 0 and not pair.original.string(INFO+9))
		require(readdir(pair, 0) == 0)
		require(readdir(pair) == 0 and pair.original.string(INFO+9) == b"LONGNA~1.GCO")


def damaged(pair):
	def scan(raw):
		prepare(pair, header(), sectors(raw.ljust(1024, b"\0"), 74))
		destination(pair)
		require(opendir(pair) == 0)
		require(readdir(pair) == 0)

	record = short_entry(ALIAS)
	for length in (1, 12, 13, 14, 26, 247, 248, 253, 254, 255, 256, 260):
		scan(long_entries("X"*length, ALIAS)+record)
		require(pair.original.string(INFO+9) == b"LONGNA~1.GCO")
		require(pair.original.string(NAME) == (b"X"*length if length <= 253 else b""), length)
	for pos, value in product(range(64), (0, 0x41, 0xe5, 0xff)):
		parts = bytearray(long_entries("Model for Q5.gcode", ALIAS))
		parts[pos] = value
		scan(parts+record)
	for attr in range(64):
		scan(short_entry(b"FLAGS      ", attr=attr | 0xc0)+record)
	for slot in (0, 15, 16, 30, 31, 32):
		scan(TRASH*slot+record*(slot < 32))
		require(pair.original.string(INFO+9) == (b"LONGNA~1.GCO" if slot < 32 else b""))
		require(readdir(pair) == 0 and not pair.original.string(INFO+9))


def errors(pair):
	for visible, tail, fail in product((False, True), (0, 1, 7, END), (None, 10, 76, 81)):
		fat = bytearray(512)
		# Use a FAT32 root and a FAT32 link to distinguish the two error exits.
		link(fat, 3, 2, tail)
		blocks = {10: bytes(fat), 76: TRASH*15+(short_entry(ALIAS) if visible else TRASH), 81: bytes(512)}
		prepare(pair, header(3), blocks, fail=("read", fail))
		pair.write(VOLUME+40, 2)
		require(opendir(pair) == 0)
		destination(pair)
		code = readdir(pair)
		expected = 1 if fail in (10, 76) or (not visible and tail == 7 and fail == 81) else int(tail < 2)*2
		require(code == expected, visible, tail, fail)
		if code:
			require(bool(pair.original.read(DIR+16)) == (visible and fail != 76))
	prepare(pair, header(dirty=1, sector=555), {74: bytes(512)}, fail=("write", 555))
	require(opendir(pair) == 0)
	require(readdir(pair) == 1)
	for visible in (False, True):
		prepare(pair, header(), {74: TRASH*15+(short_entry(ALIAS) if visible else TRASH)})
		require(opendir(pair) == 0)
		pair.write(DIR+6, 65535, 2)
		pair.write(DIR+20, WINDOW+480)
		require(readdir(pair) == 0 and not pair.original.read(DIR+16))


def verify(pair):
	pair.reset()
	with intercept(pair, *NAME_SERVICES):
		conversion(pair)
		call_frames(pair)
		metadata(pair)
		validity(pair)
		mounting(pair)
		listing(pair)
		damaged(pair)
		errors(pair)
