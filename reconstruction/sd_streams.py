"""Write, seek, close and reopen files on independent sparse cards."""
from itertools import product
from random import Random

from machine import require
from sd_blocks import BUFFER, VOLUME, header, intercept, media
from sd_files import FILE, DONE, CACHE, POSITION, FLAGS, descriptor, fragmented, link
from sd_names import NAME_SERVICES
from sd_open import prepare, opened, read, close

END = 0x0fffffff


def write(pair, data):
	pair.write(BUFFER, data or b"\xff")
	pair.write(DONE, 12345)
	require(pair.call("file_write", FILE, BUFFER, len(data), DONE, results=1, limit=1000000) == 0)
	require(pair.original.read(DONE) == len(data))


def seek(pair, target, expected=None):
	require(pair.call("file_seek", FILE, target, results=1, limit=1000000) == 0)
	require(pair.original.read(POSITION) == (target if expected is None else expected))


def blank(pair, kind, size, entries=32):
	fat = bytearray(512)
	if kind == 3:
		link(fat, kind, 2, END)
	blocks = {10: bytes(fat), 74: bytes(512), 75: bytes(512)}
	blocks.update({76+i: bytes(512) for i in range(size*(entries-2))})
	card = prepare(pair, header(kind, size=size, entries=entries), blocks)
	if kind == 3:
		pair.write(VOLUME+40, 2)
	return card


def sessions(pair):
	rng = Random(0xbb0c)
	for kind, size in product((1, 2, 3), (1, 2, 4)):
		card = blank(pair, kind, size)
		require(opened(pair, mode=3 | 4) == 0)
		content = bytearray()
		for length in (0, 9, 500, 7, 1024, 2049, 1, 510, 1900):
			chunk = rng.randbytes(length)
			write(pair, chunk)
			content += chunk
			require(pair.original.read(POSITION) == pair.original.read(FILE+12) == len(content))
		# Alternate buffered changes, direct multi-sector overwrites and reads.
		for offset, length in ((1, 17), (0, 1024), (511, 515), (1024, 1), (1023, 5), (2048, 2056)):
			seek(pair, offset)
			chunk = rng.randbytes(length)
			write(pair, chunk)
			content[offset:offset+length] = chunk
			seek(pair, offset)
			read(pair, content[offset:offset+length], length)
		close(pair)
		require(10 in card and card[10] == card[42])
		require(opened(pair) == 0)
		read(pair, bytes(content), 0xffffffff)
		for target in (0, 1024, 512, 16, 0xffffffff):
			seek(pair, target, min(target, len(content)))
			read(pair, content[target:target+71], 71)
		close(pair)


def scattered(pair):
	for kind, size in product((1, 2, 3), (1, 2, 4)):
		chain, data, blocks = fragmented(kind, size)
		for flags in (1, 3):
			pair.write(VOLUME, header(kind, size=size, entries=4000))
			pair.write(FILE, descriptor(len(data), start=chain[0], flags=flags))
			media(pair, blocks)
			content = bytearray(data)
			for offset in (0, 1, 3, 511, 512, size*512, size*512+1, 17, len(data)-19, 512, 513):
				seek(pair, offset)
				if flags == 3:
					replacement = bytes([offset & 255])*17
					write(pair, replacement)
					content[offset:offset+17] = replacement
					seek(pair, offset)
				read(pair, content[offset:offset+37], 37)


def extend(pair):
	for kind, size in product((1, 2, 3), (1, 2, 4)):
		blank(pair, kind, size)
		require(not opened(pair, mode=3 | 16))
		stride = size*512
		for target in (1, 512, stride, stride+1, stride*3, 45, stride*4+33):
			seek(pair, target)
		write(pair, b"END")
		close(pair)
		require(not opened(pair))
		seek(pair, stride*4+33)
		read(pair, b"END", 100)
		close(pair)
		for op, capacity in product(("write", "seek"), (0, 1, 2)):
			# FAT32 uses cluster 2 as its root. Only the next clusters can be allocated.
			blank(pair, kind, size, entries=capacity+2+(kind == 3))
			require(not opened(pair, mode=3 | 4))
			if op == "write":
				length = (capacity+1)*stride+1
				pair.write(BUFFER, b"X"*length)
				require(pair.call("file_write", FILE, BUFFER, length, DONE, results=1) == 0)
				require(pair.original.read(DONE) == capacity*stride)
			else:
				seek(pair, 0xffffffff, capacity*stride)
			require(pair.original.read(POSITION) == pair.original.read(FILE+12) == capacity*stride)
			close(pair)


def faults(pair):
	for flags, drive, status in ((1, 1, 7), (0x82, 1, 2), (2, 0, 3), (3, 99, 3)):
		pair.write(VOLUME, header(drive=drive))
		pair.write(FILE, descriptor(5, flags=flags))
		pair.write(DONE, 79)
		require(pair.call("file_write", FILE, BUFFER, 1, DONE, results=1) == status)
		require(not pair.original.read(DONE))
		if status != 7:
			require(pair.call("file_seek", FILE, 1, results=1) == status)
	for file in (0, FILE):
		pair.write(FILE, 0)
		require(pair.call("file_write", file, BUFFER, 1, DONE, results=1) == 9)
		require(pair.call("file_seek", file, 1, results=1) == 9)
	for size in (0xffffffff, 0xfffffffe, 0xfffffff0):
		pair.write(VOLUME, header())
		pair.write(FILE, descriptor(size, flags=3))
		require(pair.call("file_write", FILE, BUFFER, 32, DONE, results=1) == 0)
		require(not pair.original.read(DONE) and not pair.original.events)
		require(pair.original.read(FLAGS, 1) == 0x23)
	for kind in (1, 2, 3):
		chain, data, blocks = fragmented(kind, 1)
		first, second = [76+n-2 for n in chain[:2]]
		pair.write(VOLUME, header(kind, entries=4000))
		pair.write(FILE, descriptor(len(data), start=chain[0], flags=3))
		media(pair, blocks, fail=("read", first))
		require(pair.call("file_write", FILE, BUFFER, 5, DONE, results=1) == 1)
		require(not pair.original.read(DONE) and pair.original.read(FLAGS, 1) == 0x83)
		for fault in (("read", 10), ("read", first), ("write", first), ("read", second), ("write", second)):
			for op in ("seek", "write_short", "write_blocks"):
				pair.write(VOLUME, header(kind, entries=4000))
				pair.write(FILE, descriptor(len(data), start=chain[0], flags=3))
				media(pair, blocks, fail=fault)
				if op == "seek":
					pair.call("file_seek", FILE, 513, results=1)
				else:
					n = 513 if op == "write_short" else 1024
					pair.call("file_write", FILE, BUFFER, n, DONE, results=1)
				if pair.original.read(FLAGS, 1) & 0x80:
					require(pair.call("file_seek", FILE, 0, results=1) == 2)
		for fault in (("read", 10), ("write", first), ("read", second)):
			pair.write(VOLUME, header(kind, entries=4000))
			pair.write(FILE, descriptor(len(data), flags=0x63, position=5, start=chain[0],
				cluster=chain[0], sector=first))
			pair.write(CACHE, data[:512])
			media(pair, blocks, fail=fault)
			require(pair.call("file_seek", FILE, 513, results=1) == 1)
		for target in (0, 1, 2, 170, 512, 1024):
			pair.write(VOLUME, header(kind, entries=4000))
			pair.write(FILE, descriptor(0, flags=3, start=0))
			media(pair, blocks, fail=("read", 10))
			require(pair.call("file_seek", FILE, target, results=1) == int(bool(target)))
		for first_cluster in (0, 1, 4000, 0xffffffff):
			pair.write(VOLUME, header(kind, entries=4000))
			pair.write(FILE, descriptor(0, flags=3, start=first_cluster))
			media(pair, blocks, fail=("read", 10))
			pair.call("file_write", FILE, BUFFER, 1, DONE, results=1)
			require(pair.original.read(FLAGS, 1) & 0x80 and not pair.original.read(DONE))


def mixed(pair):
	# Check the stream against an independent byte string after each read.
	rng = Random(0x5d06)
	for kind in (1, 2, 3):
		blank(pair, kind, 2)
		require(opened(pair, mode=3 | 4) == 0)
		content = bytearray()
		pos = 0
		for _ in range(80):
			choice = rng.randrange(4)
			length = rng.choice((1, 2, 71, 511, 512, 513, 1057))
			if choice == 0:
				pos = rng.randrange(len(content)+1)
				seek(pair, pos)
			elif choice == 1:
				part = content[pos:pos+length]
				read(pair, part, length)
				pos += len(part)
			elif choice == 2:
				require(pair.call("file_sync", FILE, results=1) == 0)
			else:
				part = rng.randbytes(length)
				write(pair, part)
				content[pos:pos+length] = part
				pos += length
			require(pair.original.read(POSITION) == pos and pair.original.read(FILE+12) == len(content))
		close(pair)
		require(not opened(pair))
		read(pair, content, len(content)+1)
		close(pair)


def verify(pair):
	pair.reset(Random(0xc4e0).randbytes(65536))
	with intercept(pair, *NAME_SERVICES):
		sessions(pair)
		scattered(pair)
		extend(pair)
		faults(pair)
		mixed(pair)
