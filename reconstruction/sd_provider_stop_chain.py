"""Confirm Stop on a three-cluster recovery file with two complete FAT copies."""
from collections import Counter
from contextlib import ExitStack
from struct import pack_into

from display_dispatch_test import FLAGS
from display_leveling import PAGE
from machine import require
from recovery_service_test import fixture
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import press
from sd_board_complete import foreground
from sd_board_job import OPTIONS, OK, ControlPanel
from sd_board_mount import PFT
from sd_board_restore import CHAIN, DATA, JOB, RESTART, progress
from sd_board_resume import prepare
from sd_files import FILE, POSITION, link
from sd_position import ACTIVE, OFFSET, RECORD
from sd_provider_restore_fault import boot
from sd_provider_stop_guard import ERROR, start
from sd_reopen import STATUS

# The FAT12 entries for 341 and 682 start at bytes 511 and 1023.
# Fill the neighboring packed entries so a changed nibble is visible.
CLUSTERS = (4, 341, 682)
CASES = ((0,), (1,), (0, 2), (0, 1), (1, 2))


def table(v, blocks):
	count = {1: 3, 2: 3, 3: 6}[v.fat]
	require(count <= v.width)
	return bytearray().join(blocks.get(v.first+i, bytes(512)) for i in range(count))


def media(k):
	v, _, offset = prepare(k, 2, 2048)
	require(offset == RESTART)
	image, disk = fixture(v)
	root = bytearray(disk[v.root])
	pack_into("<I", root, 64+28, len(DATA))
	pack_into("<I", root, 32+28, 2*v.size*512+100)
	disk[v.root] = bytes(root)
	for i, cluster in enumerate(CHAIN):
		for n in range(v.size):
			at = 512*(v.size*i+n)
			disk[v.data+v.size*(cluster-2)+n] = DATA[at:at+512].ljust(512, b"\0")
	fat = table(v, disk)
	for n in (340, 683):
		link(fat, v.fat, n, 0xfffffff)
	for n, following in zip(CLUSTERS, (341, 682, 0xfffffff), strict=True):
		link(fat, v.fat, n, following)
		if n != 4:
			disk[v.data+v.size*(n-2)] = bytes([n % 256])*512
	for i in range(0, len(fat), 512):
		sector = v.first+i//512
		disk[sector] = disk[sector+v.width] = bytes(fat[i:i+512])
	return v, image, disk


def expected_disk(v, disk, free):
	expected = dict(disk)
	root = bytearray(disk[v.root])
	root[32] = 0xe5
	expected[v.root] = bytes(root)
	fat = table(v, disk)
	for n in CLUSTERS:
		link(fat, v.fat, n, 0)
	for i in range(0, len(fat), 512):
		sector = v.first+i//512
		expected[sector] = expected[sector+v.width] = bytes(fat[i:i+512])
	if v.fat == 3:
		require(free != 0xffffffff)
		info = bytearray(disk[v.base+1])
		pack_into("<I", info, 488, free+len(CLUSTERS))
		expected[v.base+1] = bytes(info)
	return expected


def transfers(v, faults, failed):
	# A second root lookup or write must be for the same sector.
	first = [False, False] if 0 in faults else [False]
	if faults != (0, 1):
		first += [True, True] if faults != (0,) else [True]
	result = [(w, v.root, 1, i in faults) for i, w in enumerate(first)]
	if failed:
		return result
	# On FAT12 each split entry is read across two sectors, then both
	# sectors are loaded again to change their portions of the entry.
	ops = [(False, 0)]
	if v.fat == 1:
		for i in (0, 1):
			ops.extend(((True, i), (False, i+1), (False, i), (True, i), (False, i+1)))
		ops.append((True, 2))
	else:
		last = 0
		for i in ((1, 2) if v.fat == 2 else (2, 5)):
			ops.extend(((True, last), (False, i)))
			last = i
		ops.append((True, last))
	for write, offset in ops:
		result.append((write, v.first+offset, 1, False))
		if write:
			result.append((True, v.first+v.width+offset, 1, False))
	if v.fat == 3:
		result.append((True, v.base+1, 1, False))
	return result


def confirmed(b, disk, faults):
	v, m = b.volume, b.m
	failed = faults in ((0, 1), (1, 2))
	press([b], OPTIONS, 21)
	require(not b.paths and b.disk.blocks == disk)
	b.watch()
	first = len(b.disk.transfers)
	before = b.visits["q5_dispatch_command"]
	free = m.read(VOLUME+16)
	for index in faults:
		b.inject_at(index)
	press([b], OK, 1)
	require(b.uart[-1] == (ERROR if failed else b"") and m.read(FLAGS, 1) == 4)
	require(b.lookups == [(VOLUME, PFT[2:])]*(1+int(0 in faults)) and not b.paths)
	chain = [(VOLUME, n, int(i != 0), 0xe5) for i, n in enumerate(CLUSTERS)]
	require(b.release == ([] if failed else chain))
	expected = disk if failed else expected_disk(v, disk, free)
	trace = transfers(v, faults, failed)
	foreground([b], "consume confirmed Stop")
	require(b.disk.transfers[first:] == trace, faults, b.disk.transfers[first:], trace)
	require(b.disk.blocks == expected, [s for s in expected if expected[s] != b.disk.blocks.get(s)])
	require(not b.played and b.visits["q5_dispatch_command"] == before)
	require(not m.read(FILE) and not m.read(LOCKS) and not m.read(FILE+ACTIVE, 1) and not b.uart[-1])
	require(not m.read(FLAGS, 1) and not m.read(STATUS, 1) and m.read(PAGE, 1) == 1)
	require(m.read(RECORD, 1) == b.eeprom[0x44c] == 0xa9)
	b.check()
	return failed


def exercise(sections, entries, panel, k, faults):
	v, image, disk = media(k)
	with ExitStack() as stack:
		b = start(stack, sections, entries, panel, v, image, disk)
		failed = confirmed(b, disk, faults)
		image, disk, irqs = bytes(b.eeprom), dict(b.disk.blocks), len(b.served)
	with ExitStack() as stack:
		b = boot(stack, sections, entries, panel, v, bytearray(image), disk)
		m = b.m
		require(b.disk.blocks == disk and not b.played and not m.read(FILE+ACTIVE, 1))
		if failed:
			require(b.opens[-1] == (JOB, 1) and len(b.seeks) == 2)
			require(m.read(FILE+OFFSET) == m.read(POSITION) == RESTART)
			require(m.read(PAGE, 1) == 6 and m.read(STATUS, 1) == 4)
			require(m.read(RECORD, 1) == b.eeprom[0x44c] == 0xa8)
			progress([b], 0, 0)
		else:
			require(b.opens[-1] == (PFT, 1) and not b.seeks)
			require(m.read(PAGE, 1) == 1 and not m.read(STATUS, 1))
			require(not m.read(LOCKS) and not m.read(FILE))
			require(m.read(RECORD, 1) == b.eeprom[0x44c] == 0xa9)
		b.check()
		return dict(boots=2, stops=1, faults=len(faults), home=int(not failed), paused=int(failed),
			clusters_freed=0 if failed else len(CLUSTERS), sdio=irqs+len(b.served))


def verify(sections, entries):
	panel = ControlPanel(sections, entries)
	total = Counter()
	for k in (1000, 5000, 90000):
		for faults in CASES:
			total.update(exercise(sections, entries, panel, k, faults))
	return dict(total)
