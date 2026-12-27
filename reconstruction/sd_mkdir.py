"""Create, populate and remove nested directories on sparse FAT cards."""
from itertools import product

from machine import require
from sd_blocks import VOLUME, DIR, header, intercept
from sd_files import link
from sd_names import NAME_SERVICES, PATH, conversion, short_entry
from sd_allocation import END, USED
from sd_open import SAMPLE, prepare, boot_volume, opened, read, close
from sd_streams import blank, write
from sd_list import INFO, NAME, destination, opendir, readdir
from sd_remove import unlink


def mkdir(pair, path=b"1:/PARTS"):
	pair.write(PATH, path+b"\0")
	return pair.call("fat_mkdir", PATH, results=1, limit=2000000)


def dots(cluster, parent=0):
	return (short_entry(b".          ", cluster, 0, 16)+short_entry(b"..         ", parent, 0, 16)).ljust(512, b"\0")


def nested(pair):
	for kind, size, name in product((1, 2, 3), (1, 2, 4), (b"PARTS", b"Recent \x81@ models", b"q5")):
		card = blank(pair, kind, size)
		parent = b"1:/"+name
		child = parent+b"/Child Folder"
		path = child+b"/TEST.GCO"
		free = pair.original.read(VOLUME+16)
		for index, current in enumerate((parent, child)):
			require(mkdir(pair, current) == 0)
			cluster = (3 if kind == 3 else 2)+index
			first = 76+size*(cluster-2)
			require(card[first] == dots(cluster, cluster-1 if index else 0))
			for i in range(1, size):
				require(card[first+i] == bytes(512))
			require(mkdir(pair, current) == 8)
			require(opendir(pair, current) == 0)
			require(pair.original.read(DIR+8) == cluster)
			destination(pair)
			require(readdir(pair) == 0 and not pair.original.string(INFO+9))
			require(opened(pair, current) == 4)
		require(opened(pair, path, mode=7) == 0)
		write(pair, SAMPLE)
		close(pair)
		require(mkdir(pair, path) == 8)
		require(unlink(pair, parent) == 7)
		require(unlink(pair, child) == 7)
		require(opened(pair, path) == 0)
		read(pair, SAMPLE, 64)
		close(pair)
		for current in (path, child, parent):
			require(unlink(pair, current) == 0)
		require(pair.original.read(VOLUME+16) == free)
		require(opendir(pair, parent) == 5)


def mount(pair):
	for n, size, copies, partition in product((2048, 4086, 65525, 65526), (1, 4), (1, 2), (0, 2048)):
		kind, blocks = boot_volume(n, size=size, copies=copies, partition=partition)
		fat = bytearray(512)
		link(fat, kind, 2, END)
		if kind == 3:
			link(fat, kind, 3, END)
		blocks[partition+(32 if kind == 3 else 1)] = bytes(fat)
		card = prepare(pair, bytes(52), blocks)
		require(mkdir(pair) == 0)
		cluster = 18 if kind == 3 else 3
		first = pair.original.read(VOLUME+44)+(cluster-2)*size
		require(card[first] == dots(cluster))
		require(opendir(pair, b"1:/PARTS") == 0)
		require(pair.original.read(DIR+8) == cluster)
		require(unlink(pair, b"1:/PARTS") == 0)
		require(opened(pair) == 0)
		read(pair, SAMPLE, 64)
		close(pair)
	for bad in (0, 2048):
		_, blocks = boot_volume(8000, partition=2048)
		prepare(pair, bytes(52), blocks, fail=("read", bad))
		require(mkdir(pair) == 1)
	for path, code in ((b"2:/", 11), (b"/", 12), (b"1:/", 8), (b"1:BAD?", 6),
			(b"1:/A/B", 5), (b"1:/Q5.CFG/B", 5), (b"1:/Q5.CFG", 8)):
		prepare(pair, header(), {74: short_entry(b"Q5      CFG").ljust(512, b"\0")})
		require(mkdir(pair, path) == code)
	for flag, expected in ((0, 1), (1, 3), (4, 10)):
		prepare(pair, bytes(52), {}, drive=0)
		pair.write(0x200028b4, flag, 1)
		require(mkdir(pair, b"LOCAL") == expected)


def allocation(pair):
	for kind, cluster in ((1, 341), (1, 682), (2, 256), (3, 0x10007)):
		root = 76 if kind == 3 else 74
		blocks = {root: bytes(512)}
		offset = cluster*(0, 12, 16, 32)[kind]//8
		for i in {offset//512, (offset+1)//512}:
			blocks[10+i] = bytes(512)
		card = prepare(pair, header(kind, entries=cluster+2), blocks)
		if kind == 3:
			pair.write(VOLUME+40, 2)
		pair.write(VOLUME+12, cluster-1)
		require(mkdir(pair) == 0)
		require(card[76+cluster-2] == dots(cluster))
		require(opendir(pair, b"1:/PARTS") == 0)
		require(pair.original.read(DIR+8) == cluster)
		require(unlink(pair, b"1:/PARTS") == 0)
	for kind, value in product((1, 2, 3), (1, END)):
		fat = bytearray(512)
		for i in range(2, 20):
			link(fat, kind, i, value)
		prepare(pair, header(kind, entries=20), {10: bytes(fat), 74: bytes(512), 76: bytes(512)})
		if kind == 3:
			pair.write(VOLUME+40, 2)
		require(mkdir(pair) == (2 if value == 1 else 7))


def failures(pair):
	for kind, size in product((1, 2, 3), (1, 4)):
		fat = bytearray(512)
		if kind == 3:
			link(fat, 3, 2, END)
		root = 76 if kind == 3 else 74
		first = 76+size if kind == 3 else 76
		for op, target in (("read", root), ("read", 10), ("write", 10), ("write", 42),
				("write", root), ("write", first), ("write", first+size-1), ("write", 9)):
			blocks = {root: bytes(512), 10: bytes(fat)}
			card = prepare(pair, header(kind, size=size, entries=16), blocks, fail=(op, target))
			if kind == 3:
				pair.write(VOLUME+40, 2)
			code = mkdir(pair)
			require(code == (0 if target in (42, 9) else 1), kind, size, op, target)
			if code:
				require(not card[root][0])
	for kind in (1, 2):
		card = prepare(pair, header(kind, entries=32), {74: USED*16, 75: USED*16, 10: bytes(512)})
		before = pair.original.read(VOLUME+16)
		# The fixed root cannot grow. Stock returns end of directory here.
		require(mkdir(pair) == 4)
		require(pair.original.read(VOLUME+16) == before)
		require(card[76] == dots(2))
		require(pair.call("fat_sync", VOLUME, results=1) == 0 and card[10] == bytes(512))


def growth(pair):
	for kind, gap in product((1, 2, 3), (10, 14, 15, 16)):
		fat = bytearray(512)
		link(fat, kind, 2, END)
		link(fat, kind, 3, END)
		root = 76 if kind == 3 else 74
		blocks = {10: bytes(fat), root: short_entry(b"MODELS     ", 3, 0, 16).ljust(512, b"\0"),
			77: (USED*gap).ljust(512, b"\0")}
		card = prepare(pair, header(kind, entries=32), blocks)
		if kind == 3:
			pair.write(VOLUME+40, 2)
		path = b"1:/MODELS/Long folder name"
		require(mkdir(pair, path) == 0)
		require(card[78] == dots(4, 3))
		require(opendir(pair, b"1:/MODELS") == 0)
		destination(pair)
		for _ in range(gap+1):
			require(readdir(pair) == 0)
		require(pair.original.string(NAME) == b"Long folder name")
		require(unlink(pair, path) == 0)


def verify(pair):
	pair.reset()
	with intercept(pair, *NAME_SERVICES):
		conversion(pair)
		nested(pair)
		mount(pair)
		allocation(pair)
		failures(pair)
		growth(pair)
