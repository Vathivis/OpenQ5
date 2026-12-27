"""Use the project's sparse card fixtures in complete register, open, read and close sessions."""
from itertools import product
from random import Random
from struct import pack, pack_into

import sd_fixture
from machine import require
from sd_blocks import BUFFER, LOCKS, VOLUMES, VOLUME, WINDOW, header, intercept, media
from sd_files import DONE, FILE, FLAGS, POSITION, link
from sd_names import NAME_SERVICES, PATH, conversion, short_entry, long_entries
from sd_allocation import END, sectors, snapshot

SECOND, THIRD = 0x20003000, 0x20003400
GENERATION = LOCKS+24
SAMPLE = b"G1 X17.125 Y-4.50\nG28\n"
CFG = b"1:/Q5.CFG"


def prepare(pair, fs, blocks, *, drive=1, fail=None):
	pair.write(LOCKS, bytes(36))
	pair.write(VOLUMES+drive*4, VOLUME)
	pair.write(VOLUME, bytes(0x234))
	pair.write(VOLUME, fs)
	pair.write(FILE, b"\xcd"*0x228)
	return media(pair, blocks, fail=fail)


def opened(pair, path=CFG, mode=1, file=FILE):
	pair.write(PATH, path+b"\0")
	return pair.call("file_open", file, PATH, mode, results=1, limit=2000000)


def read(pair, expected, count, file=FILE):
	pair.write(DONE, 0xdeadbeef)
	require(pair.call("file_read", file, BUFFER, count, DONE, results=1) == 0)
	require(pair.original.read(DONE) == len(expected))
	require(pair.original.cpu.mem_read(BUFFER, len(expected)) == expected)


def close(pair, file=FILE):
	require(pair.call("file_close", file, results=1) == 0)
	require(not pair.original.read(file))


def round_trip(pair):
	for fat32, data in product((False, True), (SAMPLE, b"", None, bytes(range(256))*2)):
		fs, blocks = sd_fixture.volume(data, fat32)
		pair.write(LOCKS, bytes(36))
		require(pair.call("volume_register", 1, VOLUME, results=1) == 0)
		pair.write(VOLUME, fs)
		media(pair, blocks)
		for repeat in range(2):
			require(opened(pair) == (4 if data is None else 0))
			reads = [e[2] for e in pair.original.events if e[0] == "read"]
			first = [0, sd_fixture.PARTITION, sd_fixture.FSINFO, sd_fixture.ROOT32] if fat32 else [sd_fixture.ROOT]
			require(reads == ([] if repeat else first))
			if data is not None:
				read(pair, data[:3], 3)
				read(pair, data[3:], 1024)
				read(pair, b"", 3)
				close(pair)
				require(not pair.original.read(LOCKS))
		require(pair.call("volume_register", 1, 0, results=1) == 0)
		require(not pair.original.read(VOLUME, 1))
	for failure in (0, sd_fixture.PARTITION, sd_fixture.FSINFO, sd_fixture.ROOT32, sd_fixture.FILE32):
		prepare(pair, *sd_fixture.volume(SAMPLE, True), fail=("read", failure))
		code = opened(pair)
		if failure in (sd_fixture.FSINFO, sd_fixture.FILE32):
			require(code == 0)
			if failure == sd_fixture.FSINFO:
				read(pair, SAMPLE, 64)
			else:
				require(pair.call("file_read", FILE, BUFFER, 64, DONE, results=1) == 1)
			close(pair)
		else:
			require(code == 1 and not pair.original.read(FILE))
	for partitioned, count in product((False, True), range(3)):
		disk, sequence = sd_fixture.large_card(SAMPLE, partitioned)
		prepare(pair, *disk)
		reads = []
		for i, path in enumerate((b"1:/FRONT.GCO", b"1:/REAR.GCO")[:count]):
			obj = (FILE, SECOND)[i]
			require(opened(pair, path, file=obj) == 0)
			reads.extend(e[2] for e in pair.original.events if e[0] == "read" and e[2] in sequence)
			read(pair, b"G1 ", 3, obj)
		require(opened(pair, file=THIRD) == (18 if count == 2 else 0))
		reads.extend(e[2] for e in pair.original.events if e[0] == "read" and e[2] in sequence)
		require(reads == sequence[:-1], reads)
		if count < 2:
			read(pair, SAMPLE, 255, THIRD)
			require(pair.original.events[0][2] == sequence[-1])
			close(pair, THIRD)
		for obj in (FILE, SECOND)[:count]:
			read(pair, b"X1 Y2\n", 6, obj)
			close(pair, obj)
		require(opened(pair) == 0)
		close(pair)


def boot_volume(clusters, *, size=1, copies=2, partition=0):
	kind = 3 if clusters >= 65526 else 2 if clusters >= 4086 else 1
	reserved, roots = (32, 0) if kind == 3 else (1, 32)
	fat = ((clusters+2)*(0, 12, 16, 32)[kind]+4095)//4096
	root = reserved + copies*fat
	data = root + roots//16
	total = data + clusters*size
	boot = bytearray(512)
	pack_into("<HBHBHHBH", boot, 11, 512, size, reserved, copies, roots, total if total < 65536 else 0,
		248, fat if kind != 3 else 0)
	if total >= 65536:
		pack_into("<I", boot, 32, total)
	if kind == 3:
		pack_into("<IIH", boot, 36, fat, 0, 2)
		pack_into("<H", boot, 48, 1)
		boot[82:90] = b"FAT32   "
	else:
		boot[54:62] = b"FAT16   " if kind == 2 else b"FAT12   "
	boot[510:] = b"\x55\xaa"
	blocks = {partition: bytes(boot)}
	if partition:
		mbr = bytearray(512)
		mbr[450] = 12
		pack_into("<II", mbr, 454, partition, total)
		mbr[510:] = b"\x55\xaa"
		blocks[0] = bytes(mbr)
	if kind == 3:
		info = bytearray(sd_fixture.fat32_headers()[sd_fixture.FSINFO])
		pack_into("<II", info, 488, 123, 17)
		blocks[partition+1] = bytes(info)
	start = 3 if kind == 3 else 2
	blocks[partition+root] = short_entry(b"Q5      CFG", start, len(SAMPLE)).ljust(512, b"\0")
	blocks[partition+data+(start-2)*size] = SAMPLE.ljust(512, b"\0")
	return kind, blocks


def mount(pair):
	for clusters, size, copies, partition in product((2, 339, 340, 341, 4085, 4086, 65525, 65526, 90000),
			(1, 8), (1, 2), (0, 2048)):
		kind, blocks = boot_volume(clusters, size=size, copies=copies, partition=partition)
		prepare(pair, b"\0" + b"\x71"*0x233, blocks)
		pair.write(GENERATION, 65535, 2)
		pair.write(LOCKS, pack("<IIHH", VOLUME, 12, 7, 256)*2)
		require(opened(pair) == 0, clusters, size, copies, partition)
		require(pair.original.read(VOLUME, 1) == kind and pair.original.read(VOLUME+24) == clusters+2)
		require(pair.original.read(GENERATION, 2) == pair.original.read(FILE+4, 2) == 0)
		require(pair.original.read(VOLUME+32) == partition)
		require(pair.original.read(VOLUME+16) == (123 if kind == 3 else 0xffffffff))
		read(pair, SAMPLE, 64)
		close(pair)
	for clusters in (1000, 8192, 100000):
		kind, blocks = boot_volume(clusters)
		for offset, value in ((510, b"\0"), (11, b"\0\x04"), (13, b"\0"), (13, b"\x03"),
				(14, b"\0\0"), (16, b"\0"), (16, b"\x03"), (17, b"\x01"), (19, b"\x01\0"),
				(17, b"\x10\0" if kind == 3 else b"\0\0"), (36 if kind == 3 else 22, b"\x01\0\0\0"),
				(82 if kind == 3 else 54, b"XYZ")):
			boot = bytearray(blocks[0])
			boot[offset:offset+len(value)] = value
			prepare(pair, bytes(0x234), {**blocks, 0: bytes(boot)})
			require(opened(pair) == 13, kind, offset, value)
			require(not pair.original.read(FILE))
	for offset in (0, 484, 510):
		_, blocks = boot_volume(100000)
		info = bytearray(blocks[1])
		info[offset] ^= 1
		prepare(pair, bytes(0x234), {**blocks, 1: bytes(info)})
		require(opened(pair) == 0 and pair.original.read(VOLUME+16) == 0xffffffff)
		close(pair)


def modes(pair):
	for path, wanted in ((b"2:/q", 11), (b"9:", 11), (b"x:", 12), (b"/Q5.CFG", 12), (b"0:", 12),
			(b"1:/", 6), (b"1:/bad?", 6), (b"1:", 6), (b"1:/no/file", 5)):
		prepare(pair, *sd_fixture.volume(SAMPLE, False))
		require(opened(pair, path) == wanted and not pair.original.read(FILE))
	require(opened(pair, file=0) == 9)
	for status, mode in product((0, 1, 4, 5), (1, 2, 16)):
		prepare(pair, bytes(0x234), {}, drive=0)
		pair.write(0x200028b4, status, 1)
		expected = 3 if status & 1 else 10 if status == 4 and mode != 1 else 1
		require(opened(pair, b"Q5.CFG", mode) == expected)
	for attr, mode in product((0, 1, 16, 32, 33, None), (*range(32), 0x81, 0xff)):
		root = bytes(512) if attr is None else short_entry(b"Q5      CFG", 0, 0, attr).ljust(512, b"\0")
		prepare(pair, header(), {74: root})
		code = opened(pair, mode=mode)
		if attr is None:
			want = 0 if mode & 28 else 4
		elif mode & 28:
			want = 7 if attr & 17 else 8 if mode & 4 else 0
		else:
			want = 4 if attr & 16 else 7 if attr & 1 and mode & 2 else 0
		require(code == want, mode, attr, code)
		if not code:
			expected = mode & 31
			if attr is None:
				expected |= 8
			if expected & 8:
				expected |= 32
			require(pair.original.read(FLAGS, 1) == expected)
			close(pair)
		else:
			require(not pair.original.read(FILE))
	for mode, holders in product((1, 2, 4, 8, 16), (1, 256)):
		prepare(pair, *sd_fixture.volume(SAMPLE, False))
		pair.write(LOCKS, pack("<IIHH", VOLUME, 0, 0, holders))
		require(opened(pair, mode=mode) == (0 if mode == 1 and holders == 1 else 16))
	prepare(pair, *sd_fixture.volume(None, False))
	pair.write(LOCKS, pack("<IIHH", VOLUME, 0, 17, 1)*2)
	require(opened(pair, mode=10) == 18)


def truncate(pair):
	for kind in (1, 2, 3):
		chain = (341, 682, 5) if kind == 1 else (2, 381, 5)
		fat = bytearray(1536)
		for n, target in zip(chain, (*chain[1:], END)):
			link(fat, kind, n, target)
		sector = 76 if kind == 3 else 74
		root = short_entry(b"Q5      CFG", chain[0], 1025).ljust(512, b"\0")
		for fault in (None, ("write", sector), ("read", 10), ("write", 10), ("read", 11)):
			card = prepare(pair, header(kind, entries=4000), {sector: root, **sectors(fat, 10)}, fail=fault)
			if kind == 3:
				pair.write(VOLUME+40, 2)
			code = opened(pair, mode=10)
			if code:
				require(fault and code == 1 and not pair.original.read(FILE))
				continue
			require(pair.original.read(POSITION+4) == pair.original.read(FILE+16) == 0)
			require(pair.original.read(VOLUME+12) == chain[0]-1)
			require(pair.original.read(VOLUME+16) == 0x234567+3)
			updated = snapshot(pair, card)
			for n in chain:
				offset = n*(0, 12, 16, 32)[kind]
				byte, shift = divmod(offset, 8)
				table = b"".join(updated[i] for i in range(10, 13))
				value = int.from_bytes(table[byte:byte+4], "little") >> shift
				require(not value & (0, 4095, 65535, END)[kind])
			close(pair)
	for bad, code in ((1, 2), (4096, 2), (0, 0)):
		root = short_entry(b"Q5      CFG", bad, 800).ljust(512, b"\0")
		prepare(pair, header(), {74: root})
		require(opened(pair, mode=10) == code)


def new_names(pair):
	for text in ("New File.gcode", "test.gco", "Long File " + "x"*190 + ".CFG", "MiXeD.txt"):
		path = b"1:/" + text.encode()
		card = prepare(pair, header(), {74: bytes(512), 75: bytes(512)})
		require(opened(pair, path, 6) == 0)
		close(pair)
		require(opened(pair, path, 1) == 0)
		read(pair, b"", 65)
		close(pair)
		if " " in text:
			alias = bytes(pair.original.cpu.mem_read(pair.original.read(FILE+32), 11))
			require((card[74]+card[75]).startswith(long_entries(text, alias)))


def nested_stream(pair):
	# Start from a partition table and read a long name below a subdirectory.
	# Include a FAT32 cluster whose high word is nonzero and both split FAT12 links.
	for count, chain in ((1000, (341, 682, 5)), (8192, (2, 300, 5)), (90000, (70000, 300, 5))):
		base = 2048
		kind, blocks = boot_volume(count, size=2, partition=base)
		boot = blocks[base]
		fat_start = base + (32 if kind == 3 else 1)
		fat_size = int.from_bytes(boot[36:40] if kind == 3 else boot[22:24], "little")
		root = fat_start + 2*fat_size
		data = root + (0 if kind == 3 else 2)
		fat = bytearray(fat_size*512)
		payload = Random(count).randbytes(2167)
		for i, (n, following) in enumerate(zip(chain, (*chain[1:], END))):
			link(fat, kind, n, following)
			blocks.update(sectors(payload[i*1024:i*1024+1024].ljust(1024, b"\0"), data+(n-2)*2))
		blocks.update(sectors(fat, fat_start))
		blocks[root] = short_entry(b"PRINTS     ", 4, 0, 16).ljust(512, b"\0")
		alias = b"PLAN~1  GCO"
		lfn = long_entries("中 print plan.gcode", alias)
		blocks[data+4] = (lfn + short_entry(alias, chain[0], len(payload))).ljust(512, b"\0")
		prepare(pair, bytes(0x234), blocks)
		require(pair.call("volume_register", 1, VOLUME, results=1) == 0)
		path = b"1:/prints/\x81\x40 print plan.gcode"
		require(opened(pair, path) == 0)
		require(pair.original.read(FILE+16) == chain[0])
		read(pair, payload[:17], 17)
		read(pair, payload[17:1600], 1583)
		read(pair, payload[1600:], 4096)
		read(pair, b"", 1)
		require(pair.call("volume_register", 1, VOLUME, results=1) == 0)
		require(opened(pair, path, file=SECOND) == 0)
		require(pair.call("file_read", FILE, BUFFER, 8, DONE, results=1) == 9)
		require(pair.original.read(DONE) == 0)
		read(pair, payload, len(payload), SECOND)
		close(pair, SECOND)


def verify(pair):
	pair.reset(Random(0xb1d0).randbytes(65536))
	with intercept(pair, *NAME_SERVICES):
		conversion(pair)
		round_trip(pair)
		mount(pair)
		modes(pair)
		truncate(pair)
		new_names(pair)
		nested_stream(pair)
