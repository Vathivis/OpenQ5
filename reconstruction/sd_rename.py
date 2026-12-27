"""Verify rename, including a change to the parent of a populated directory."""
from itertools import product
from random import Random
from struct import pack

from machine import require
from sd_blocks import DIR, VOLUME, LOCKS, header, intercept
from sd_files import link
from sd_names import NAME_SERVICES, PATH, conversion, short_entry, long_entries
from sd_allocation import END, USED
from sd_open import CFG, SAMPLE, boot_volume, prepare, opened, read, close
from sd_streams import blank, write
from sd_list import INFO, NAME, destination, opendir, readdir
from sd_remove import unlink, OLD
from sd_mkdir import mkdir, dots

NEW_PATH = 0x20004300
ALIAS = b"Q5      CFG"


def rename(pair, old=CFG, new=b"/FRESH.CFG"):
	pair.write(PATH, old+b"\0")
	pair.write(NEW_PATH, new+b"\0")
	return pair.call("fat_rename", PATH, NEW_PATH, results=1, limit=2000000)


def validity(pair):
	for old, new, code in ((b"2:", b"", 11), (b"/", b"X", 12), (b"1:/", b"X", 4),
			(b"1:/MISS", b"X", 4), (b"1:/BAD?", b"X", 6), (b"1:/MISS/X", b"X", 5),
			(CFG, b"1:/FRESH.CFG", 6), (CFG, b"0:/Y", 6), (CFG, b"Q5.CFG", 8),
			(CFG, b"/q5.cfg", 8), (CFG, b"Q5.CFG/X", 5), (CFG, b"A/B", 5),
			(CFG, b"/", 8), (CFG, b"BAD?", 6), (CFG, b"", 8)):
		blocks = {74: short_entry(ALIAS).ljust(512, b"\0")}
		card = prepare(pair, header(), blocks)
		require(rename(pair, old, new) == code, old, new)
		require(card == blocks)
	for flag, expected in ((0, 1), (1, 3), (4, 10)):
		prepare(pair, bytes(52), {}, drive=0)
		pair.write(0x200028b4, flag, 1)
		require(rename(pair, b"LOCAL") == expected)
	for index, locked in product((0, 4), (None, 0, 1)):
		root = (OLD*index+short_entry(ALIAS)).ljust(512, b"\0")
		prepare(pair, header(), {74: root})
		for slot in (0, 1):
			pair.write(LOCKS+12*slot, pack("<IIHH", VOLUME, 0, index if slot == locked else 31, 1))
		require(rename(pair) == (16 if locked is not None else 0))


def metadata(pair):
	rng = Random(0xe8f4)
	for attr, gap, new in product((0, 1, 2, 3, 4, 16, 17, 32, 55), (0, 14, 15, 16), (b"file.txt", b"FILE.TXT")):
		record = ALIAS+bytes([attr, 0xe7])+rng.randbytes(19)
		root = (USED*gap+record).ljust(1024, b"\0")
		card = prepare(pair, header(), {74: root[:512], 75: root[512:]})
		require(rename(pair, new=new) == 0)
		expected = bytearray(root)
		expected[gap*32] = 0xe5
		expected[(gap+1)*32:(gap+2)*32] = b"FILE    TXT"+bytes([attr | 32, 24 if new.islower() else 0])+record[13:]
		require(card[74]+card[75] == expected, gap, attr, new)


def mount(pair):
	for n, size, copies, partition in product((512, 4086, 65525, 65526), (1, 4), (1, 2), (0, 2048)):
		_, blocks = boot_volume(n, size=size, copies=copies, partition=partition)
		prepare(pair, bytes(52), blocks)
		require(rename(pair) == 0)
		require(opened(pair) == 4)
		require(opened(pair, b"1:/FRESH.CFG") == 0)
		read(pair, SAMPLE, 64)
		close(pair)
	for bad in (0, 2048):
		_, blocks = boot_volume(8000, partition=2048)
		prepare(pair, bytes(52), blocks, fail=("read", bad))
		require(rename(pair) == 1)


def files(pair):
	for kind, size, names in product((1, 2, 3), (1, 4), (
			(b"A.GCO", b"B.GCO"), (b"Test \x81@ file.gco", b"MORE.GCO"),
			(b"cutting.gco", b"Model \x81@ copy.gcode"), (b"x"*155, b"y"*160))):
		blank(pair, kind, size)
		old = b"1:/"+names[0]
		new = b"/"+names[1]
		require(opened(pair, old, mode=7) == 0)
		write(pair, SAMPLE*32)
		require(rename(pair, old, new) == 16)
		close(pair)
		require(rename(pair, old, new) == 0)
		require(opened(pair, old) == 4)
		require(opened(pair, b"1:"+new) == 0)
		read(pair, SAMPLE*32, 1024)
		close(pair)
		require(rename(pair, b"1:"+new, b"/"+names[0]) == 0)
		require(unlink(pair, old) == 0)


def moves(pair):
	for kind, size in product((1, 2, 3), (1, 4)):
		card = blank(pair, kind, size)
		base = b"1:/Outer"
		old = base+b"/First child"
		dest = b"1:/Second"
		new = dest+b"/Moved \x81@ subdirectory"
		for path in (base, old, dest):
			require(mkdir(pair, path) == 0)
		require(opened(pair, old+b"/DATA.BIN", mode=7) == 0)
		write(pair, SAMPLE)
		close(pair)
		require(opendir(pair, old) == 0)
		start = pair.original.read(DIR+8)
		sector = pair.original.read(DIR+16)
		require(opendir(pair, dest) == 0)
		parent = pair.original.read(DIR+8)
		require(rename(pair, old, new[2:]) == 0)
		require(card[sector][:64] == dots(start, parent)[:64])
		require(opendir(pair, old) == 5)
		require(opendir(pair, dest) == 0)
		destination(pair)
		require(readdir(pair) == 0 and pair.original.string(NAME) == new.split(b"/")[-1])
		require(pair.original.read(INFO+8, 1) == 48)
		require(opened(pair, new+b"/DATA.BIN") == 0)
		read(pair, SAMPLE, 64)
		close(pair)
		require(rename(pair, new, b"/THIRD") == 0)
		require(card[sector][:64] == dots(start)[:64])
		require(rename(pair, b"1:/THIRD/DATA.BIN", b"/Outer/New name.txt") == 0)
		require(opened(pair, base+b"/New name.txt") == 0)
		read(pair, SAMPLE, 64)
		close(pair)
		for path in (base+b"/New name.txt", b"1:/THIRD", base, dest):
			require(unlink(pair, path) == 0)


def failures(pair):
	for gap, op, bad in product((0, 15, 16), ("read", "write"), (74, 75)):
		record = (USED*gap+short_entry(ALIAS)).ljust(1024, b"\0")
		prepare(pair, header(), {74: record[:512], 75: record[512:]}, fail=(op, bad))
		touched = (op == "read" or gap < 16) if bad == 74 else gap >= 15
		require(rename(pair) == int(touched), gap, op, bad)
	for op, bad in product(("read", "write"), (74, 77, 78)):
		root = short_entry(b"OLD        ", 3, 0, 16)+short_entry(b"DEST       ", 4, 0, 16)
		blocks = {74: root.ljust(512, b"\0"), 77: dots(3), 78: dots(4)}
		prepare(pair, header(), blocks, fail=(op, bad))
		require(rename(pair, b"1:/OLD", b"/DEST/NEW") == 1, op, bad)
	for cluster in (0, 1, 4096):
		root = short_entry(b"OLD        ", cluster, 0, 16)+short_entry(b"DEST       ", 4, 0, 16)
		prepare(pair, header(), {74: root.ljust(512, b"\0"), 78: dots(4)})
		require(rename(pair, b"1:/OLD", b"/DEST/NEW") == 2)
	for second in (b"..", b"X.", b".X"):
		root = short_entry(b"OLD        ", 3, 0, 16)+short_entry(b"DEST       ", 4, 0, 16)
		blocks = {74: root.ljust(512, b"\0"), 77: dots(3)[:32]+second+dots(3)[34:], 78: dots(4)}
		card = prepare(pair, header(), blocks)
		require(rename(pair, b"1:/OLD", b"/DEST/NEW") == 0)
		require(card[77][58] == (4 if second[1] == 46 else 0))
	prepare(pair, header(), {74: short_entry(ALIAS)+USED*15, 75: USED*16})
	require(rename(pair) == 4)


def split_aliases(pair):
	for kind, gap in product((1, 2, 3), (14, 15, 16, 29)):
		fat = bytearray(512)
		link(fat, kind, 2, 11)
		link(fat, kind, 11, END)
		alias = b"SOURCE~1GCO"
		name = "Source record.gcode"
		payload = long_entries(name, alias)+short_entry(alias, 3, len(SAMPLE))
		root = (OLD*gap+payload).ljust(1024, b"\0")
		first, second = (76, 85) if kind == 3 else (74, 75)
		blocks = {10: bytes(fat), first: root[:512], second: root[512:], 77: SAMPLE.ljust(512, b"\0")}
		card = prepare(pair, header(kind, entries=4000), blocks)
		if kind == 3:
			pair.write(VOLUME+40, 2)
		require(rename(pair, b"1:/"+name.encode(), b"/NEW.GCO") == 0)
		joined = card[first]+card[second]
		require(all(joined[i*32] == 0xe5 for i in range(gap, gap+3)))
		require(opened(pair, b"1:/NEW.GCO") == 0)
		read(pair, SAMPLE, 64)
		close(pair)


def verify(pair):
	pair.reset()
	with intercept(pair, *NAME_SERVICES):
		conversion(pair)
		validity(pair)
		metadata(pair)
		mount(pair)
		files(pair)
		moves(pair)
		failures(pair)
		split_aliases(pair)
