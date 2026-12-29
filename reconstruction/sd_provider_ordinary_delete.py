"""Keep list and ordinary delete requests independent of confirmed Stop cleanup."""
from collections import Counter

from machine import REGS, require
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import call, scratch
from sd_board_close_fault import DIRTY, WINDOW
from sd_board_complete import foreground
from sd_board_resume import DONE, FAN, JOB
from sd_board_stop_result import steps
from sd_board_swap import ORIGINAL, card
from sd_files import FILE, POSITION, link
from sd_main_loop import WRITING
from sd_provider_stop_guard import ERROR as STOP_ERROR
from sd_position import ACTIVE, OFFSET
from sd_provider_drain import boot, readback
from sd_provider_missing import ERROR
from sd_scan import PENDING

NAME = JOB[3:]


def evict(b):
	# A read of the end marker for the job evicts any cached root.
	with scratch([b]):
		call([b], {1: 0xfff, 2: 0xffff, 3: 0xfffffff}[b.volume.fat], "fat_get", VOLUME, 5)
	require(b.m.read(VOLUME+0x30) == b.volume.first)


def listing(b, present, failed=False):
	b.send(b"M20\n")
	require(b.requests[-1] == (20, b"1:"))
	records = b"" if failed else b"Q5.CFG\r\n"+(NAME+b"\r\n" if present else b"")
	reply = b"Begin file list\r\n"+records+b"End file list\r\n"+(ERROR if failed else b"")
	require(b.uart[-1] == b"M20\nok 0\r\n"+reply+b"Echo:M20 \r\n")
	require(not b.m.read(FILE) and not b.m.read(LOCKS) and not b.records)


def list_error(sections, entries, k):
	v = card(ORIGINAL, clusters=k)
	b = boot(sections, entries, v)
	evict(b)
	start = len(b.served)
	b.failure, b.fault = start, 2
	listing(b, False, failed=True)
	require(b.disk.transfers[start:] == [(False, v.root, 1, True)])
	listing(b, True)
	require(b.disk.transfers[start+1:] == [(False, v.root, 1, False)])
	require(b.disk.blocks == v.blocks and not b.played and not b.m.read(PENDING, 1))
	b.check()
	return dict(boots=1, lists=2, faults=1, sdio=len(b.served))


def delete(sections, entries, k, fail):
	v = card(ORIGINAL, clusters=k)
	b = boot(sections, entries, v)
	m = b.m
	evict(b)
	paths = []

	def unlink(u, pc, width, user):
		paths.append(m.string(u.reg_read(REGS[0])))

	b.at(entries["q5_fat_unlink"], unlink)
	first = len(b.served)
	if fail is not None:
		b.failure, b.fault = first+fail, 2
	b.send(b"M30 "+NAME+b"\n")
	# A failed lookup must stop before unlink can modify a directory.
	want_paths = [] if fail == 0 else [JOB]
	require(paths == want_paths and b.requests == [(30, NAME)])
	present = fail is not None
	require(b.uart[-1].count(ERROR) == int(present) and STOP_ERROR not in b.uart[-1])
	actions = steps(v)[:6 if v.fat == 3 else 5]
	if present:
		actions = actions[:fail+1]
	expected = [(w, sector, 1, i == fail) for i, (w, sector) in enumerate(actions)]
	for i in range(2):
		foreground([b], ("poll after M30", i))
		require(not b.uart[-1] and paths == want_paths and b.disk.transfers[first:] == expected)
		require(not m.read(FILE) and not m.read(LOCKS) and not m.read(PENDING, 1) and not m.read(WRITING, 1))
	require(not m.read(DIRTY, 1) and not b.played)
	if present:
		require(b.disk.blocks == v.blocks)
		if fail == 1:
			require(m.read(VOLUME+0x30) == v.root and m.read(WINDOW+32, 1) == 0xe5)
			# The failed deletion must not become visible at the next
			# lookup or overwrite the card during a later upload.
			require(not m.read(VOLUME, 1))
			listing(b, True)
			require(b.disk.blocks == v.blocks and not any(w for w, *_ in b.disk.transfers[first+2:]))
	else:
		root = bytearray(v.blocks[v.root])
		root[32] = 0xe5
		fat = bytearray(v.blocks[v.first])
		link(fat, v.fat, 5, 0)
		require(b.disk.blocks[v.root] == bytes(root))
		require(b.disk.blocks[v.first] == b.disk.blocks[v.first+v.width] == bytes(fat))
	b.check()
	# Rebuild from the actual media, so the listing cannot use the old window.
	n = boot(sections, entries, v, dict(b.disk.blocks))
	listing(n, present)
	n.send(b"M32 "+NAME+b"\n")
	require(n.requests == [(20, b"1:"), (32, NAME)])
	require(n.uart[-1].count(ERROR) == int(not present))
	require(n.m.read(FILE+ACTIVE, 1) == int(present))
	if present:
		for line in ORIGINAL.splitlines():
			foreground([n], line)
		require([record[0] for record in n.played] == ORIGINAL.splitlines())
		require(n.m.read(FILE+OFFSET) == n.m.read(POSITION) == len(ORIGINAL) and n.m.read(FAN, 1) == 17)
		foreground([n], "original EOF")
		require(n.uart[-1] == DONE and not n.m.read(FILE+ACTIVE, 1))
		n.send(b"M22\n")
	else:
		require(not n.played and not n.m.read(FAN, 1))
	require(not n.m.read(FILE) and not n.m.read(LOCKS) and n.disk.blocks == b.disk.blocks)
	n.check()
	if fail == 1:
		b.send(b"M28 NEW.GCO\n")
		require(m.read(WRITING, 1) == 1)
		b.send(b"M105\n")
		b.send(b"M29\n")
		require(not m.read(WRITING, 1) and not m.read(FILE))
		require(b.disk.blocks[v.root][32:64] == v.blocks[v.root][32:64])
		require(readback(b, JOB, ORIGINAL.splitlines()) == len(ORIGINAL))
		require(readback(b, b"1:/NEW.GCO", [b"M105"]) == 5)
		b.check()
	return dict(boots=2, lists=1+int(fail == 1), deletes=1, faults=int(present), commands=len(n.played),
		sdio=len(n.served)+len(b.served))


def verify(sections, entries):
	total = Counter()
	for k in (1000, 5000, 90000):
		total.update(list_error(sections, entries, k))
		for fail in (None, 0, 1):
			total.update(delete(sections, entries, k, fail))
	return dict(total)
