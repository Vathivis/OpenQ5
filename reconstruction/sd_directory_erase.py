"""Observe directory erasure when its FAT link changes on the second traversal."""
from itertools import product

from machine import require
from sd_allocation import END, USED
from sd_blocks import LOCKS, VOLUME, header, intercept
from sd_files import link
from sd_names import NAME_SERVICES, conversion, long_entries, short_entry
from sd_open import close, opened, prepare
from sd_remove import unlink
from sd_rename import rename

ALIAS = b"LONGFI~1GCO"
NEW = b"FRESH   CFG"
FOLDER = short_entry(b"PARTS      ", 2, 0, 16).ljust(512, b"\0")


def setup(pair, kind, blocks):
	card = prepare(pair, header(kind, entries=4000), blocks)
	if kind == 3:
		pair.write(VOLUME+40, 2)
	return card


def after_erase(pair, kind, result):
	read = pair.original.handlers["q5_sd_read_blocks"]

	def changed(m, buf, sector, count, other):
		# Only the read after the first directory write sees this response.
		# Keep both disk images unchanged except for actual firmware writes.
		erased = any(e[0] == "write" and e[2] == 76 for e in m.events)
		if sector != 10 or not erased:
			return read(m, buf, sector, count, other)
		require(count == 1)
		if result is None:
			m.events.append(("read", buf, sector, count))
			return 5
		require(read(m, buf, sector, count, other) == 0)
		data = bytearray(m.cpu.mem_read(buf, 512))
		link(data, kind, 2, result)
		m.write(buf, bytes(data))
		return 0

	pair.mock("sd_read_blocks", changed)


def erase(pair, kind, text, left, operation, result):
	fat = bytearray(512)
	link(fat, kind, 2, 7)
	link(fat, kind, 7, END)
	lfn = long_entries(text, ALIAS)
	head = USED*(16-left)+lfn[:32*left]
	tail = lfn[32*left:]+short_entry(ALIAS, 0, 0)
	require(len(head) == 512 and 0 < len(tail) < 512)
	blocks = {10: bytes(fat), 76: head, 81: tail.ljust(512, b"\0")}
	parent = b"/" if kind == 3 else b"/PARTS/"
	if kind != 3:
		blocks[74] = FOLDER
	card = setup(pair, kind, blocks)
	after_erase(pair, kind, result)
	old = b"1:"+parent+text.encode()
	new = parent+b"FRESH.CFG"
	code = rename(pair, old, new) if operation == rename else unlink(pair, old)
	expected = 0 if result == 7 else 1 if result is None else 2
	require(code == expected, operation.__name__, kind, result, code)
	# On rename the new short entry is already on disk before erasing the old name.
	writes = ([81] if operation == rename else [])+[76]+([81] if not expected else [])
	m = pair.original
	require([e[2] for e in m.events if e[0] == "write"] == writes)
	require(not m.read(VOLUME+4, 1) and not m.read(LOCKS))
	first = bytearray(head)
	last = bytearray(blocks[81])
	for p in range(len(head)-32*left, 512, 32):
		first[p] = 0xe5
	if operation == rename:
		last[len(tail):len(tail)+32] = short_entry(NEW, 0, 0)
	if not expected:
		for p in range(0, len(tail), 32):
			last[p] = 0xe5
	require(card == {**blocks, 76: bytes(first), 81: bytes(last)})
	# A fresh window sees the original chain and only the persisted directory bytes.
	setup(pair, kind, card)
	require(opened(pair, old) == 4)
	require(opened(pair, b"1:"+parent+b"LONGFI~1.GCO") == (0 if expected else 4))
	if expected:
		close(pair)
	require(opened(pair, b"1:"+new) == (0 if operation == rename else 4))
	if operation == rename:
		close(pair)


def child_names(pair):
	# A child scan that runs out of UTF-16 slots must still notice the
	# following live short entry and refuse to remove the directory.
	dots = short_entry(b".          ", 3, 0, 16)+short_entry(b"..         ", 0, 0, 16)
	for kind, length in product((1, 2, 3), (253, 254, 255, 256, 260, 261)):
		fat = bytearray(512)
		link(fat, kind, 3, 12)
		link(fat, kind, 12, END)
		children = (dots+long_entries("A"*length, ALIAS)+short_entry(ALIAS, 0, 0)).ljust(1024, b"\0")
		root = 76 if kind == 3 else 74
		blocks = {root: short_entry(b"PARTS      ", 3, 0, 16).ljust(512, b"\0"),
			10: bytes(fat), 77: children[:512], 86: children[512:]}
		card = setup(pair, kind, blocks)
		require(unlink(pair, b"1:/PARTS") == 7 and card == blocks)
		require(not any(e[0] == "write" for e in pair.original.events))


def verify(pair):
	pair.reset()
	with intercept(pair, *NAME_SERVICES):
		conversion(pair)
		for kind, (text, left), operation, result in product((1, 2, 3), (
				("Long file.gco", 1), ("Long file example.gco", 2),
				("Another long example file.gcode", 1)), (unlink, rename), (0, 1, 7, 4000, END, None)):
			erase(pair, kind, text, left, operation, result)
		child_names(pair)
