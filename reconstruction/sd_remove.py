"""Compare unlink, including its separate partition search and FSInfo rules."""
from itertools import product
from random import Random
from struct import pack, pack_into

from machine import require
from sd_blocks import VOLUME, LOCKS, header, intercept
from sd_files import link, fragmented
from sd_names import NAME_SERVICES, PATH, conversion, short_entry, long_entries
from sd_allocation import END
from sd_open import CFG, prepare, boot_volume, opened, read, close
from sd_streams import blank, write

ALIAS = b"Q5      CFG"
OLD = b"\xe5"+bytes(31)


def unlink(pair, path=CFG):
	if path is not None:
		pair.write(PATH, path+b"\0")
	return pair.call("fat_unlink", PATH if path is not None else 0, results=1, limit=2000000)


def permissions(pair):
	for path, code in ((None, 11), (b"3:", 11), (b"", 12), (b"X:/", 11), (b"23:X", 11), (b":", 11),
			(b"1:/A:B", 6), (b"1:/", 6), (b"1:BAD?", 6), (b"1:MISS", 4), (b"1:/A/B", 5),
			(b"\x81@:bad", 11), (b"AAAA:BAD", 11), (b"1234\x01:", 12)):
		prepare(pair, header(), {74: bytes(512)})
		require(unlink(pair, path) == code, path)
	for index, attr, locked in product((0, 3), (0, 1, 16, 17, 32, 33), (None, 0, 1)):
		record = short_entry(ALIAS, 0, 0, attr)
		card = prepare(pair, header(), {74: (OLD*index+record).ljust(512, b"\0")})
		for slot in (0, 1):
			pair.write(LOCKS+12*slot, pack("<IIHH", VOLUME, 0, index if slot == locked else 31, 1))
		code = 16 if locked is not None else 7 if attr & 1 else 0
		require(unlink(pair) == code)
		require(card[74][index*32] == (ord("Q") if code else 0xe5))
	prepare(pair, header(), {74: bytes(512)})
	pair.write(LOCKS, pack("<IIHH", VOLUME, 0, 0, 1))
	require(unlink(pair, b"1:/") == 16)
	for flag, expected in ((0, 1), (1, 3), (4, 10), (5, 3)):
		prepare(pair, bytes(52), {}, drive=0)
		pair.write(0x200028b4, flag, 1)
		require(unlink(pair, b"Q5.CFG") == expected)


def create_delete(pair):
	rng = Random(0xd4b8)
	for kind, size, path in product((1, 2, 3), (1, 4), (CFG, b"1:/View \x81@ model.gco", b"1:/"+b"x"*180)):
		card = blank(pair, kind, size)
		payload = rng.randbytes(1024*size+1)
		before = pair.original.read(VOLUME+16)
		require(opened(pair, path, mode=7) == 0)
		write(pair, payload)
		require(unlink(pair, path) == 16)
		close(pair)
		require(opened(pair, path) == 0)
		read(pair, payload, len(payload))
		require(unlink(pair, path) == 16)
		close(pair)
		require(unlink(pair, path) == 0)
		require(pair.original.read(VOLUME+16) == before)
		require(card[76 if kind == 3 else 74][0] == 0xe5)
		require(unlink(pair, path) == 4)
		require(opened(pair, path) == 4)
		require(opened(pair, path, mode=7) == 0)
		close(pair)
		require(unlink(pair, path) == 0)


def fragmented_files(pair):
	for kind, free, start in product((1, 2, 3), (False, True), (0, 14, 15, 16, 29)):
		chain, data, blocks = fragmented(kind, 1)
		root = 74 if kind != 3 else 82
		alias = b"TESTRE~1GCO"
		name = "Test reading.gcode"
		payload = long_entries(name, alias)+short_entry(alias, chain[0], len(data))
		content = (OLD*start+payload).ljust(1024, b"\0")
		if kind == 3:
			fat = bytearray(blocks[10])
			link(fat, 3, 8, 24)
			link(fat, 3, 24, END)
			blocks[10] = bytes(fat)
		second = root+1 if kind != 3 else 98
		blocks.update({root: content[:512], second: content[512:]})
		card = prepare(pair, header(kind, entries=4000), blocks)
		if kind == 3:
			pair.write(VOLUME+40, 8)
		pair.write(VOLUME+16, 77 if free else 0xffffffff)
		path = b"1:/"+name.encode()
		require(unlink(pair, path) == 0)
		require(pair.original.read(VOLUME+16) == (80 if free else 0xffffffff))
		expected = bytearray(content)
		for index in range(start, start+3):
			expected[32*index] = 0xe5
		require(card[root]+card[second] == expected)
		cleared = bytearray(b"".join(blocks[10+i] for i in range(3)))
		for cluster in chain:
			link(cleared, kind, cluster, 0)
		require(b"".join(card[10+i] for i in range(3)) == cleared)
		require(opened(pair, b"1:TESTRE~1.GCO") == 4)


def partitions(pair):
	for n, size, copies, slot in product((341, 4085, 4086, 65525, 65526), (1, 4), (1, 2), range(5)):
		base = 1024 if slot else 0
		kind, blocks = boot_volume(n, size=size, copies=copies, partition=base)
		if slot:
			mbr = bytearray(blocks[0])
			record = mbr[446:462]
			mbr[446:462] = bytes(16)
			for i in range(slot-1):
				mbr[450+i*16] = 11
				pack_into("<I", mbr, 454+i*16, 10+i)
				blocks[10+i] = bytes(510)+(b"\x55\xaa" if i % 2 else bytes(2))
			mbr[446+(slot-1)*16:462+(slot-1)*16] = record
			blocks[0] = bytes(mbr)
		if slot > 1:
			prepare(pair, bytes(52), blocks)
			require(opened(pair) == 13)
		prepare(pair, bytes(52), blocks)
		pair.write(LOCKS, pack("<IIHH", VOLUME, 8, 0, 256)*2)
		require(unlink(pair, b"1:/MISSING") == 4)
		require(pair.original.read(VOLUME, 1) == kind)
		require(pair.original.read(VOLUME+32) == base)
		require(pair.original.read(VOLUME+12) == (17 if kind == 3 else 0xffffffff))
		require(pair.original.read(VOLUME+5, 1) == (0 if kind == 3 else 128))
		require(not pair.original.read(LOCKS) and not pair.original.read(LOCKS+12))
		require(not pair.original.read(VOLUME+20))
	for slot in range(4):
		mbr = bytearray(512)
		mbr[510:] = b"\x55\xaa"
		mbr[450+slot*16] = 1
		pack_into("<I", mbr, 454+slot*16, 123)
		prepare(pair, bytes(52), {0: bytes(mbr)}, fail=("read", 123))
		require(unlink(pair) == (1 if slot == 3 else 13))
	for n in (1024, 8000, 70000):
		_, blocks = boot_volume(n, partition=63)
		for offset in (11, 13, 14, 16, 17, 510, 54 if n < 70000 else 82):
			bad = bytearray(blocks[63])
			bad[offset] = 0 if offset == 14 else bad[offset] ^ 0x7f
			prepare(pair, bytes(52), {**blocks, 63: bytes(bad)})
			require(unlink(pair) == 13, n, offset)
		prepare(pair, bytes(52), blocks, fail=("read", 0))
		require(unlink(pair) == 1)
	for offset, error in product((0, 1, 2, 255), (None, 0, 484, 510, "read")):
		_, blocks = boot_volume(80000)
		boot = bytearray(blocks[0])
		boot[48] = offset
		info = bytearray(blocks[1])
		if isinstance(error, int):
			info[error] ^= 1
		blocks.update({0: bytes(boot), 1: bytes(info)})
		prepare(pair, bytes(52), blocks, fail=("read", 1) if error == "read" else None)
		require(unlink(pair, b"1:/MISSING") == 4)
		require(pair.original.read(VOLUME+5, 1) == (0 if offset == 1 and error != "read" else 128))
		require(pair.original.read(VOLUME+16) == (123 if offset == 1 and error is None else 0xffffffff))


def child_directories(pair):
	dots = short_entry(b".          ", 3, 0, 16)+short_entry(b"..         ", 0, 0, 16)
	file = short_entry(ALIAS)
	long = long_entries("A child name.gco", ALIAS)
	label = short_entry(b"VOL        ", 0, 0, 8)
	broken = bytearray(long)
	broken[13] ^= 0x10
	for kind, gap, (child, error) in product((1, 2, 3), (0, 12, 14, 17), (
			(b"", 0), (dots, 0), (file, 7), (label+OLD, 0), (long, 0), (long+file, 7),
			(bytes(broken)+file, 7), (short_entry(ALIAS, attr=9), 7), (OLD*11, 0))):
		fat = bytearray(512)
		for a, b in ((3, 12), (12, END)):
			link(fat, kind, a, b)
		records = (dots+OLD*gap+child).ljust(1024, b"\0")
		root = 76 if kind == 3 else 74
		blocks = {root: short_entry(b"PARTS      ", 3, 0, 16).ljust(512, b"\0"),
			10: bytes(fat), 77: records[:512], 86: records[512:]}
		card = prepare(pair, header(kind, entries=4000), blocks)
		if kind == 3:
			pair.write(VOLUME+40, 2)
		require(unlink(pair, b"1:/PARTS") == error)
		require(card[root][0] == (ord("P") if error else 0xe5))
		if error:
			require(blocks == card)
	for kind, eoc in product((1, 2, 3), (0, 1, END)):
		fat = bytearray(512)
		link(fat, kind, 3, eoc)
		root = 76 if kind == 3 else 74
		blocks = {root: short_entry(ALIAS, 3, 0, 16).ljust(512, b"\0"), 10: bytes(fat), 77: dots+OLD*14}
		prepare(pair, header(kind, entries=4000), blocks)
		if kind == 3:
			pair.write(VOLUME+40, 2)
		require(unlink(pair) == (0 if eoc == END else 2))


def failures(pair):
	for kind in (1, 2, 3):
		chain, data, blocks = fragmented(kind, 1)
		root = 82 if kind == 3 else 74
		blocks[root] = short_entry(ALIAS, chain[0], len(data)).ljust(512, b"\0")
		for op, target in product(("read", "write"), (root, 10, 11, 12, 42, 43, 44, 9)):
			prepare(pair, header(kind, entries=4000), blocks, fail=(op, target))
			if kind == 3:
				pair.write(VOLUME+40, 8)
			code = unlink(pair)
			if target == root or target == 10:
				require(code == 1)
			if (target >= 42 and target != root) or target == 9:
				require(code == 0)
		for cluster in (1, 4000, 65535):
			for attr in (16, 32):
				blocks[root] = short_entry(ALIAS, cluster, 0, attr).ljust(512, b"\0")
				prepare(pair, header(kind, entries=4000), blocks)
				if kind == 3:
					pair.write(VOLUME+40, 8)
				require(unlink(pair) == 2)
	for bad in (74, 77, 10):
		blocks = {74: short_entry(ALIAS, 3, 0, 16).ljust(512, b"\0"), 77: OLD*16, 10: bytes(512)}
		card = prepare(pair, header(), blocks, fail=("read", bad))
		require(unlink(pair) == 1 and card == blocks)


def cold_removal(pair):
	for n, offset in product((4000, 9000, 67000), (0, 63)):
		kind, blocks = boot_volume(n, partition=offset)
		fat = bytearray(512)
		link(fat, kind, 3 if kind == 3 else 2, END)
		base = offset+(32 if kind == 3 else 1)
		blocks[base] = bytes(fat)
		card = prepare(pair, bytes(52), blocks)
		pair.write(VOLUME+20, 2001)
		require(unlink(pair) == 0)
		require(card[base] == card[base+pair.original.read(VOLUME+28)])
		require(card[pair.original.read(VOLUME+44) if kind == 3 else pair.original.read(VOLUME+40)][0] == 0xe5)
		require(pair.original.read(VOLUME+20) == 2001)
		if kind == 3:
			require(int.from_bytes(card[2001][488:492], "little") == 124)
		require(opened(pair) == 4)
	_, blocks = boot_volume(80000, partition=300)
	mbr = bytearray(blocks[0])
	mbr[462:478] = mbr[446:462]
	pack_into("<I", mbr, 454, 211)
	prepare(pair, bytes(52), {**blocks, 0: bytes(mbr)}, fail=("read", 211))
	require(unlink(pair, b"1:/MISSING") == 4)
	require(pair.original.read(VOLUME+32) == 300)


def verify(pair):
	pair.reset()
	with intercept(pair, *NAME_SERVICES):
		conversion(pair)
		permissions(pair)
		create_delete(pair)
		fragmented_files(pair)
		partitions(pair)
		cold_removal(pair)
		child_directories(pair)
		failures(pair)
