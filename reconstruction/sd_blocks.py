"""Verify the disk interface, two directory locks and the FAT sector window."""
from itertools import product
from random import Random
from struct import pack

from machine import require

VOLUME, OTHER, DIR, BUFFER = 0x20009308, 0x20004000, 0x20004500, 0x20005001
LOCKS, VOLUMES, WINDOW = 0x2000b3a8, 0x2000b3c4, VOLUME + 0x34
BLOCK_SERVICES = ("sd_init", "sd_read_blocks", "sd_write_blocks")


def intercept(pair, *names):
	return pair.intercept(*names)


def media(pair, sectors, *, fail=None, error=5, init=0):
	"""Separate sparse media. Compare every call, including the bytes sent to the card."""
	cards = {m: dict(sectors) for m in pair.machines}

	def initialize(m, *_):
		m.events.append(("init",))
		return init

	def read(m, buf, sector, count, _):
		m.events.append(("read", buf, sector, count))
		if fail == ("read", sector):
			return error
		for i in range(count):
			block = cards[m][sector+i]
			require(len(block) == 512, sector+i)
			m.write(buf + 512*i, bytes(block))
		return 0

	def write(m, buf, sector, count, _):
		data = bytes(m.cpu.mem_read(buf, count*512))
		m.events.append(("write", buf, sector, count, data))
		if fail == ("write", sector):
			return error
		for i in range(count):
			cards[m][sector+i] = data[512*i:512*i+512]
		return 0

	pair.mock("sd_init", initialize)
	pair.mock("sd_read_blocks", read)
	pair.mock("sd_write_blocks", write)
	return cards[pair.original]


def disk(pair):
	for drive, status in product((0, 1, 2, 3, 255), (0, 1, 4, 255)):
		valid = drive in (1, 2)
		pair.write(0x200028b4, status, 1)
		media(pair, {}, init=status)
		require(pair.call("disk_initialize", drive, results=1) == (0 if valid else status))
		require(pair.original.events == ([("init",)] if valid else []))
		require(pair.call("disk_status", drive, results=1) == int(not valid))
		require(pair.call("disk_control", drive, status, BUFFER, results=1) == (0 if valid else 4))
	for drive, op, error, count in product((0, 1, 2, 255), ("read", "write"), (0, 1, 38, 255), (0, 1, 3)):
		sector = 0xfffffff0 + count
		blocks = {sector+i: bytes([i+1])*512 for i in range(count)}
		media(pair, blocks, fail=(op, sector) if error else None, error=error)
		code = pair.call("disk_" + op, drive, BUFFER, sector, count, results=1)
		expected = (1 if op == "read" else 4) if error else 0
		require(code == (expected if drive == 1 else 4))
		require([e[:4] for e in pair.original.events] == ([(op, BUFFER, sector, count)] if drive == 1 else []))


def locking(pair):
	def slot(volume, index=37, holders=1, start=4):
		return pack("<IIHH", volume, start, index, holders)

	empty = slot(0, 0, 0, 0)
	match = slot(VOLUME)
	writer = slot(VOLUME, holders=256)
	other = slot(OTHER)
	pair.write(DIR, pack("<IHHI", VOLUME, 11, 37, 4))
	for a, b, access in product((empty, match, writer, other, slot(VOLUME, 38)),
			(empty, match, writer, other, slot(VOLUME, start=5)), (0, 1, 2)):
		pair.write(LOCKS, a+b)
		code = pair.call("fat_check_lock", DIR, access, results=1)
		hit = next((s for s in (a, b) if s in (match, writer)), None)
		if hit:
			require(code == (16 if access or hit == writer else 0))
		else:
			require(code == (0 if empty in (a, b) or access == 2 else 18))
		require(pair.original.cpu.mem_read(LOCKS, 24) == a+b)
		pair.call("fat_take_lock", DIR, access, results=1)
	for count in (0, 1, 254, 255, 256, 257, 65535):
		pair.write(LOCKS, empty + slot(VOLUME, holders=count))
		require(pair.call("fat_take_lock", DIR, 0, results=1) == 2)
		require(pair.original.read(LOCKS+22, 2) == (count+1) & 65535)
	for drive, old, new in product((0, 1, 2, 255), (0, VOLUME, OTHER), (0, VOLUME, OTHER)):
		pair.write(VOLUMES, pack("<II", old, old))
		pair.write(LOCKS, match+other)
		pair.write(VOLUME, 2, 1)
		pair.write(OTHER, 3, 1)
		require(pair.call("volume_register", drive, new, results=1) == (11 if drive >= 2 else 0))
		if drive < 2:
			require(pair.original.read(VOLUMES + drive*4) == new)
			for i, addr in enumerate((VOLUME, OTHER)):
				require(pair.original.read(LOCKS + 12*i) == (0 if addr == old else addr))
				require(pair.original.read(addr, 1) == (0 if addr in (old, new) else 2+i))


def header(kind=2, *, sector=0, dirty=0, copies=2, drive=1, info=0, entries=4096, size=1):
	return pack("<6BHHxx10I", kind, drive, size, copies, dirty, info, 7, 32,
		0x1234, 0x234567, 9, entries, 32, 8, 10, 74, 76, sector)


def flush(pair, rng):
	for sector, copies, dirty, fault in product((9, 10, 41, 42), (0, 1, 2, 3), (0, 1, 255), (None, 0, 1)):
		data = rng.randbytes(512)
		pair.write(VOLUME, header(sector=sector, dirty=dirty, copies=copies) + data)
		media(pair, {}, fail=None if fault is None else ("write", sector+32*fault))
		failed = bool(dirty and fault == 0)
		require(pair.call("fat_flush", VOLUME, results=1) == failed)
		count = max(1, copies) if 10 <= sector < 42 and not failed else 1
		require(pair.original.events == ([("write", WINDOW, sector+32*i, 1, data) for i in range(count)] if dirty else []))
		require(pair.original.read(VOLUME+4, 1) == (dirty if failed else 0))
	for kind, info, drive, dirty, failed in product((2, 3), (0, 1), (0, 1, 2), (0, 1), (None, 9, 10, 42)):
		pair.write(VOLUME, header(kind, sector=10, dirty=dirty, drive=drive, info=info) + rng.randbytes(512))
		blocks = media(pair, {}, fail=("write", failed))
		bad_write = dirty and (drive != 1 or failed == 10)
		require(pair.call("fat_sync", VOLUME, results=1) == int(bad_write or not drive))
		if info and kind == 3 and not bad_write:
			require(pair.original.read(VOLUME+5, 1) == pair.original.read(VOLUME+48) == 0)
			if drive == 1 and failed != 9:
				require(blocks[9] == pack("<4s480x4sII14x2s", b"RRaA", b"rrAa", 0x234567, 0x1234, b"\x55\xaa"))


def lookup(pair, rng):
	data = rng.randbytes(32*512)
	sectors = {10+i: data[512*i:512*i+512] for i in range(32)}
	for kind, cluster in product((0, 1, 2, 3, 4), (0, 1, 2, 3, 127, 128, 255, 256, 340, 341, 342, 682, 4095, 4096, 0xffffffff)):
		pair.write(VOLUME, header(kind))
		media(pair, sectors)
		value = pair.call("fat_get", VOLUME, cluster, results=1)
		if cluster < 2 or cluster >= 4096:
			require(value == 1)
		elif not 1 <= kind <= 3:
			require(value == 0xffffffff)
		else:
			width = (0, 12, 16, 32)[kind]
			byte, shift = divmod(cluster*width, 8)
			expected = int.from_bytes(data[byte:byte+4], "little") >> shift
			require(value == expected & ((1 << min(width, 28))-1))
			require(pair.call("fat_get", VOLUME, cluster, results=1) == value)
			if byte % 512 != 511:
				require(not pair.original.events)
	for kind, fail in product((1, 2, 3), (("write", 5), ("read", 10), ("read", 11))):
		pair.write(VOLUME, header(kind, sector=5, dirty=1))
		media(pair, sectors, fail=fail)
		cluster = (341, 256, 128)[kind-1] if fail[1] == 11 else 2
		require(pair.call("fat_get", VOLUME, cluster, results=1) == 0xffffffff)
	for kind in (1, 2, 3):
		pair.write(VOLUME, header(kind, sector=10, dirty=1) + sectors[10])
		media(pair, {}, fail=("write", 10))
		pair.call("fat_get", VOLUME, 2, results=1)
		require(not pair.original.events and pair.original.read(VOLUME+4, 1) == 1)


def verify(pair):
	rng = Random(0x9dd4)
	pair.reset(rng.randbytes(65536))
	with intercept(pair, *BLOCK_SERVICES):
		disk(pair)
		locking(pair)
		flush(pair, rng)
		lookup(pair, rng)
