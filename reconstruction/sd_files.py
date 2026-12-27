"""Read fragmented files, retain partial counts on failure and release both lock slots."""
from itertools import product
from random import Random
from struct import pack, pack_into

from machine import require
from sd_blocks import BLOCK_SERVICES, VOLUME, LOCKS, WINDOW, BUFFER, header, intercept, media

FILE, DONE = VOLUME - 0x228, 0x20004580
CACHE, FLAGS, POSITION = FILE + 0x28, FILE + 6, FILE + 8


def descriptor(size, *, flags=1, start=2, cluster=0, position=0, sector=0, lock=1):
	return pack("<IHBx8I", VOLUME, 7, flags, position, size, start, cluster, sector, 74, WINDOW+32, lock)


def link(fat, kind, cluster, value):
	if kind == 1:
		index = cluster*3//2
		shift = (cluster & 1)*4
		old = int.from_bytes(fat[index:index+2], "little")
		pack_into("<H", fat, index, (old & ~(4095 << shift)) | ((value & 4095) << shift))
	elif kind == 2:
		pack_into("<H", fat, cluster*2, value & 65535)
	else:
		pack_into("<I", fat, cluster*4, value | 0xb0000000)


def fragmented(kind, size):
	# Both FAT12 links straddle sectors. The second cluster is not adjacent.
	chain = (341, 682, 4) if kind == 1 else (2, 300, 4)
	data = Random(0xb938 + kind).randbytes(3*size*512)
	fat = bytearray(1536)
	sectors = {}
	for i, (n, following) in enumerate(zip(chain, (*chain[1:], 0xfffffff))):
		link(fat, kind, n, following)
		for j in range(size):
			offset = 512*(i*size+j)
			sectors[76 + size*(n-2) + j] = data[offset:offset+512]
	for i in range(3):
		sectors[10+i] = bytes(fat[i*512:i*512+512])
	return chain, data[:-13], sectors


def streams(pair):
	for kind, size in product((1, 2, 3), (1, 2, 4)):
		chain, data, sectors = fragmented(kind, size)
		for requests in ((0, 3, 5, 65, 438, 1, 512, 513), (511, 2, 1024, 17), (512,), (0xffffffff,)):
			pair.write(VOLUME, header(kind, size=size))
			pair.write(FILE, descriptor(len(data), start=chain[0]))
			media(pair, sectors)
			pos = 0
			for request in (*requests, 0xffffffff, 512):
				expected = data[pos:pos+request]
				pair.write(BUFFER-1, bytes([0xab])*(len(expected)+2))
				pair.write(DONE, 0xdeadbeef)
				require(pair.call("file_read", FILE, BUFFER, request, DONE, results=1) == 0)
				require(pair.original.read(DONE) == len(expected))
				require(pair.original.cpu.mem_read(BUFFER-1, len(expected)+2) == b"\xab" + expected + b"\xab")
				pos += len(expected)
				require(pair.original.read(POSITION) == pos)
				if not expected:
					require(not pair.original.events)
				if request == 0xffffffff and pos == len(expected) and pos:
					reads = [(e[2], e[3]) for e in pair.original.events if e[2] >= 76]
					expected_reads = [(76+(n-2)*size, size) for n in chain[:2]]
					if size > 1:
						expected_reads.append((76+(chain[2]-2)*size, size-1))
					expected_reads.append((76+(chain[2]-1)*size-1, 1))
					require(reads == expected_reads)
			require(pos == len(data))


def failures(pair):
	for which, value, code in (("null", 0, 9), ("volume", 0, 9), ("type", 0, 9), ("id", 8, 9),
			("drive", 0, 3), ("flags", 0x80, 2), ("flags", 0x81, 2), ("flags", 2, 7)):
		pair.write(VOLUME, header())
		pair.write(FILE, descriptor(128))
		addresses = {"volume": (FILE, 4), "type": (VOLUME, 1), "id": (FILE+4, 2),
			"drive": (VOLUME+1, 1), "flags": (FLAGS, 1)}
		if which != "null":
			address, width = addresses[which]
			pair.write(address, value, width)
		pair.write(DONE, 37)
		obj = FILE if which != "null" else 0
		require(pair.call("file_read", obj, BUFFER, 8, DONE, results=1) == code)
		require(pair.original.read(DONE) == 0 and not pair.original.events)
		if which != "flags":
			for name in ("file_sync", "file_close"):
				require(pair.call(name, obj, results=1) == code)
	for start, error in ((0, 2), (1, 2), (0xffffffff, 1), (4096, 2), (0xffff, 2)):
		pair.write(VOLUME, header())
		pair.write(FILE, descriptor(128, start=start))
		require(pair.call("file_read", FILE, BUFFER, 8, DONE, results=1) == error)
		require(pair.original.read(FLAGS, 1) == 0x81 and pair.original.read(DONE) == 0)
	for kind in (1, 2, 3):
		chain, data, sectors = fragmented(kind, 2)
		for failure, done in ((76+2*(chain[0]-2), 0), (10, 1024), (76+2*(chain[1]-2), 1024),
				(80, 2048), (81, 2560)):
			pair.write(VOLUME, header(kind, size=2))
			pair.write(FILE, descriptor(len(data), start=chain[0]))
			media(pair, sectors, fail=("read", failure))
			require(pair.call("file_read", FILE, BUFFER, len(data), DONE, results=1) == 1)
			require(pair.original.read(DONE) == pair.original.read(POSITION) == done)
			require(pair.original.cpu.mem_read(BUFFER, done) == data[:done])
			require(pair.original.read(FLAGS, 1) == 0x81)
			require(pair.call("file_read", FILE, BUFFER, 1, DONE, results=1) == 2)
			require(pair.original.read(DONE) == 0 and not pair.original.events)
		for bad in (0, 1, 0x0fffffff):
			fat = bytearray(1024)
			link(fat, kind, chain[0], bad)
			pair.write(VOLUME, header(kind, size=2, entries=4000))
			pair.write(FILE, descriptor(len(data), start=chain[0]))
			media(pair, {**sectors, 10: bytes(fat[:512]), 11: bytes(fat[512:])})
			require(pair.call("file_read", FILE, BUFFER, 1025, DONE, results=1) == 2)
			require(pair.original.read(DONE) == 1024)


def dirty(pair):
	data = bytes(range(256))*2
	sectors = {i: bytes([i])*512 for i in range(76, 80)}
	for sector, request, fault in product((75, 76, 77, 78, 79, 80), (17, 512, 1536), (None, "write", "read")):
		pair.write(VOLUME, header(size=4))
		pair.write(FILE, descriptor(2048, flags=0x43, sector=sector) + data)
		media(pair, sectors, fail=(fault, sector if fault == "write" else 76))
		code = pair.call("file_read", FILE, BUFFER, request, DONE, results=1)
		failure = fault == "read" if request >= 512 else fault and sector != 76
		require(code == bool(failure))
		if not code:
			expected = b"".join(data if n == sector else block for n, block in sectors.items())[:request]
			require(pair.original.cpu.mem_read(BUFFER, request) == expected)
		require(pair.original.read(DONE) == (0 if code else request))


def resumed(pair):
	# The first bytes come from a prior partial read. Cross a 32-bit file's
	# high bit and test an error only after that cached prefix was delivered.
	for position, fault in product((1, 508, 511, 0x7ffff1ff, 0xfffff1ff), (True, False)):
		pair.write(VOLUME, header(size=4))
		pair.write(FILE, descriptor(0xffffffff, position=position, cluster=2, sector=76) + b"A"*512)
		media(pair, {77: b"B"*512, 78: b"C"*512}, fail=("read", 77) if fault else None)
		prefix = 512 - (position & 511)
		code = pair.call("file_read", FILE, BUFFER, prefix+515, DONE, results=1)
		expected = b"A"*prefix + (b"" if fault else b"B"*512 + b"C"*3)
		require(code == int(fault) and pair.original.read(DONE) == len(expected))
		require(pair.original.cpu.mem_read(BUFFER, len(expected)) == expected)
		require(pair.original.read(POSITION) == position + len(expected))


def sync_close(pair):
	require(pair.call("fat_timestamp", results=1) == 0)
	for flags, cached, fault in product((1, 0x21, 0x43, 0x63, 0xe2), (True, False),
			(None, ("write", 76), ("write", 10), ("read", 74), ("write", 74), ("write", 9))):
		pair.write(VOLUME, header(3, sector=74 if cached else 10, dirty=not cached, info=1) + b"\x04"*512)
		pair.write(FILE, descriptor(0x12345678, start=0x1234567, flags=flags, sector=76) + b"P"*512)
		pair.write(LOCKS, pack("<IIHH", VOLUME, 0, 1, 256))
		card = media(pair, {74: b"\x04"*512}, fail=fault)
		code = pair.call("file_sync", FILE, results=1)
		if not flags & 0x20:
			require(code == 0 and not pair.original.events)
		elif not code:
			expected = bytearray(b"\x04"*512)
			expected[43] |= 32
			pack_into("<HHIHI", expected, 50, 0, 0x123, 0, 0x4567, 0x12345678)
			require(card[74] == expected)
			require(not pair.original.read(FLAGS, 1) & 0x60)
		else:
			require(code == 1)
		pair.call("file_close", FILE, results=1)
	for lock, count in product((0, 1, 2, 3, 0xffffffff), (0, 1, 2, 255, 256, 257, 65535)):
		pair.write(VOLUME, header())
		pair.write(FILE, descriptor(0, lock=lock))
		pair.write(LOCKS, pack("<IIHH", VOLUME, 43, 7, count)*2)
		code = pair.call("file_close", FILE, results=1)
		if lock in (1, 2):
			require(code == 0 and not pair.original.read(FILE))
			slot = LOCKS + (lock-1)*12
			left = 0 if count in (0, 256) else count-1
			require(pair.original.read(slot+10, 2) == left)
			require(pair.original.read(slot) == (VOLUME if left else 0))
			require(pair.call("file_close", FILE, results=1) == 9)
		else:
			require(code == 2 and pair.original.read(FILE) == VOLUME)
	for fail in (("write", 76), ("read", 74), ("write", 74)):
		pair.write(VOLUME, header())
		pair.write(FILE, descriptor(8, flags=0x63, sector=76))
		pair.write(LOCKS, pack("<IIHH", VOLUME, 4, 33, 256))
		media(pair, {74: bytes(512)}, fail=fail)
		require(pair.call("file_close", FILE, results=1) == 1)
		require(pair.original.read(FILE) == pair.original.read(LOCKS) == VOLUME)
		require(pair.original.read(LOCKS+10, 2) == 256)


def verify(pair):
	pair.reset(Random(0xc490).randbytes(65536))
	with intercept(pair, *BLOCK_SERVICES):
		streams(pair)
		failures(pair)
		dirty(pair)
		resumed(pair)
		sync_close(pair)
