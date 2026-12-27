"""Allocate FAT chains, grow directories and create short and long entries."""
from itertools import product
from random import Random

from machine import require
from sd_blocks import VOLUME, DIR, WINDOW, header, intercept, media
from sd_files import link
from sd_names import SHORT, LONG, NAME_SERVICES, directory, long_entries, short_entry

END = 0x0fffffff
INVALID = 0xffffffff
USED = short_entry(b"FULL    GCO")


def sectors(data, first):
	require(len(data) % 512 == 0)
	return {first+i: bytes(data[i*512:i*512+512]) for i in range(len(data)//512)}


def snapshot(pair, card):
	# A last sector can be dirty without a media write.
	m = pair.original
	if m.read(VOLUME+4, 1):
		return {**card, m.read(VOLUME+48): bytes(m.cpu.mem_read(WINDOW, 512))}
	return card


def allocate(pair):
	for kind in (1, 2, 3):
		for cluster in (2, 3, 127, 128, 255, 256, 341, 342, 682, 683):
			for previous, free in product((0, cluster-1 if cluster > 2 else 4), (0, 7, INVALID)):
				fat = bytearray(b"\xff"*3072)
				if kind == 3:
					for k in range(2, 700):
						link(fat, kind, k, END)
				link(fat, kind, cluster, 0)
				index = previous or cluster-1
				# Start the wraparound case close to the end of a small FAT.
				limit = 6 if cluster == 2 else 700
				pair.write(VOLUME, header(kind, entries=limit))
				pair.write(VOLUME+12, index)
				pair.write(VOLUME+16, free)
				card = media(pair, sectors(fat, 10))
				value = pair.call("fat_allocate", VOLUME, previous, results=1)
				require(value == cluster, kind, cluster, previous)
				require(pair.original.read(VOLUME+12) == cluster)
				require(pair.original.read(VOLUME+16) == ((free-1) & INVALID if free != INVALID else INVALID))
				require(pair.original.read(VOLUME+5, 1) == int(free != INVALID))
				link(fat, kind, cluster, END)
				if previous:
					link(fat, kind, previous, cluster)
				updated = snapshot(pair, card)
				require(b"".join(updated[n] for n in range(10, 16)) == fat, kind, cluster, previous)

		for previous, first, hint, want in ((0, END, 0, 0), (0, END, 5, 0), (0, END, INVALID, 0),
				(2, 3, 0, 3), (2, 0, 0, 1), (2, 1, 0, 1), (0, 1, 0, 1),
				(0, 0, 65, 2), (1, END, 0, 1), (8, END, 0, 1)):
			fat = bytearray(b"\xff"*512)
			link(fat, kind, 2, first)
			pair.write(VOLUME, header(kind, entries=8))
			pair.write(VOLUME+12, hint)
			media(pair, {10: bytes(fat)})
			require(pair.call("fat_allocate", VOLUME, previous, results=1) == want)
		for next_free in ((341, 682) if kind == 1 else (256,) if kind == 2 else (128,)):
			fat = bytearray(b"\xff"*1536)
			link(fat, kind, next_free, 0)
			for failure in (("read", 10), ("read", 11), ("write", 10), ("write", 11), ("write", 42)):
				pair.write(VOLUME, header(kind, entries=700))
				media(pair, sectors(fat, 10), fail=failure)
				pair.call("fat_allocate", VOLUME, next_free-1, results=1)


def create(pair, name, alias, flags, blocks, *, start=0, kind=2, size=1, fail=None, entries=32):
	pair.write(VOLUME, header(kind, size=size, entries=entries))
	pair.write(VOLUME+12, 1)
	if kind == 3:
		pair.write(VOLUME+40, 2)
	pair.write(DIR, directory(start))
	pair.write(LONG, (name+"\0").encode("utf-16le"))
	require(len(alias) == 11)
	pair.write(SHORT, alias+bytes([flags]))
	card = media(pair, blocks, fail=fail)
	result = pair.call("fat_create_entry", DIR, results=1, limit=2000000)
	return result, snapshot(pair, card)


def names(pair):
	alias = b"TEST    GCO"
	for used, length in product((0, 8, 14, 15, 16, 29, 31, 32), (0, 1, 12, 13, 14, 26, 27, 128, 255)):
		text = "abcdefghijklmnopqrstuvwxyz"*10
		name = text[:length]
		flags = 6 if length else 28
		root = USED*used + (b"\xe5"+b"\x55"*31)*(32-used)
		code, card = create(pair, name, alias, flags, sectors(root, 74))
		expected = long_entries(name, alias) + alias + bytes([0, flags & 24]) + bytes(19)
		if len(expected) > (32-used)*32:
			require(code == 4)
		else:
			require(code == 0)
			require(card[74]+card[75] == root[:32*used]+expected+root[32*used+len(expected):])
			require(pair.original.read(DIR+6, 2) == used+len(expected)//32-1)
	# A gap that is too short must not split a long sequence.
	root = bytes(32) + USED + bytes(960)
	code, card = create(pair, "Test.gco", alias, 6, sectors(root, 74))
	require(not code and card[74][:64] == root[:64] and pair.original.read(DIR+6, 2) == 3)
	for fault in (("read", 74), ("read", 75), ("write", 74)):
		blocks = sectors(USED*15+bytes(17*32), 74)
		code, _ = create(pair, "Test.gco", alias, 6, blocks, fail=fault)
		require(code == 1)


def collisions(pair):
	name = "Foo Bar Example.txt"
	alias = b"FOOBAREXTXT"
	def number(n):
		if n >= 6:
			for c in name:
				n = ((n//2) + (n & 1)*32768 + ord(c)) & 65535
		suffix = f"~{n:X}".encode()
		return alias[:8-len(suffix)] + suffix + b"TXT"

	for existing in range(8):
		root = b"".join(short_entry(number(n+1)) for n in range(existing))
		code, card = create(pair, name, alias, 7, sectors(root.ljust(1024, b"\0"), 74))
		require(code == 0)
		result = number(existing+1)
		require(pair.original.cpu.mem_read(SHORT, 12) == result+b"\x07")
		lfn = long_entries(name, result)
		require(card[74][len(root):len(root)+len(lfn)] == lfn)
	for base, expected in ((b"A       ", b"A~1     "), (b"ABCDE\x81@F", b"ABCDE~1 "),
			(b"ABCD\x81@EF", b"ABCD\x81@~1")):
		code, _ = create(pair, name, base+b"TXT", 7, {74: bytes(512)})
		require(not code and pair.original.cpu.mem_read(SHORT, 8) == expected)
	code, _ = create(pair, name, alias, 7, {74: bytes(512)}, fail=("read", 74))
	require(code == 1 and pair.original.read(DIR+28) == 0 and pair.original.read(SHORT+11, 1) == 0)
	root = b"".join(short_entry(number(n)) for n in range(1, 100))
	code, _ = create(pair, name, alias, 7, sectors(root.ljust(4096, b"\0"), 76), start=2, size=8)
	require(code == 7 and pair.original.read(DIR+28) == 0)


def growth(pair):
	for kind, size, remaining in product((1, 2, 3), (1, 2, 4), (0, 1)):
		fat = bytearray(512)
		link(fat, kind, 2, END)
		link(fat, kind, 3, END)
		link(fat, kind, 4, 0)
		base = 76+2*size
		root = (USED*size*16)[:size*512-remaining*32].ljust(size*512, b"\0")
		blocks = {**sectors(root, 76), 10: bytes(fat)}
		name, alias = "Test.gco", b"TEST    GCO"
		for fault in (None, ("write", 10), ("write", base), ("write", base+size-1), ("read", 10)):
			code, card = create(pair, name, alias, 6, blocks, start=2, kind=kind, size=size, fail=fault)
			require(code == int(bool(fault)), kind, size, fault)
			if not code:
				require(pair.original.read(DIR+6, 2) == size*16+1-remaining)
				require(pair.original.read(DIR+12) == 4)
				link_expected = bytearray(fat)
				link(link_expected, kind, 2, 4)
				link(link_expected, kind, 4, END)
				require(card[10] == card[42] == link_expected)
				data = b"".join(card[i] for i in range(76, 76+size)) + b"".join(card[i] for i in range(base, base+size))
				expect = (USED*(size*16-remaining)) + long_entries(name, alias) + alias
				require(data == expect.ljust(size*1024, b"\0"))
		code, _ = create(pair, name, alias, 6, blocks, start=2, kind=kind, size=size, entries=4)
		require(code == 7)


def verify(pair):
	pair.reset(Random(0x9f12).randbytes(65536))
	with intercept(pair, *NAME_SERVICES):
		allocate(pair)
		names(pair)
		collisions(pair)
		growth(pair)
