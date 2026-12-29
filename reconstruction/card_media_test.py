"""Exercise OpenQ5 mount, release and file deletion through the linked command path."""
from collections import Counter

from machine import require
from sd_blocks import LOCKS, VOLUME, VOLUMES
from sd_board_swap import ORIGINAL, card
from sd_files import FILE, link
from sd_names import short_entry
from sd_position import MOUNTED
from sd_provider_drain import boot
from sd_provider_missing import ERROR
from sd_provider_ordinary_delete import NAME, listing


def swap(sections, entries, clusters):
	v = card(ORIGINAL, clusters=clusters)
	b = boot(sections, entries, v)
	m = b.m
	listing(b, True)
	# The command stream has not sent M22. M21 must read the new card,
	# even when the previous generation has a cached root directory.
	other = card(None, clusters=clusters)
	before = len(b.disk.transfers)
	b.disk.blocks = dict(other.blocks)
	b.send(b"M21\n")
	require(ERROR not in b.uart[-1] and m.read(FILE+MOUNTED, 1))
	listing(b, False)
	sectors = [0, 2048] + ([2049] if v.fat == 3 else []) + [other.root]
	require(b.disk.transfers[before:] == [(False, addr, 1, False) for addr in sectors])
	b.disk.blocks[0] = bytes(512)
	before = len(b.disk.transfers)
	b.send(b"M21\n")
	require(b.uart[-1].count(ERROR) == 1 and not m.read(FILE+MOUNTED, 1))
	require(not m.read(VOLUME, 1) and m.read(VOLUMES+4) == VOLUME)
	require(b.disk.transfers[before:] == [(False, 0, 1, False)])
	b.disk.blocks = dict(v.blocks)
	b.send(b"M21\n")
	require(ERROR not in b.uart[-1] and m.read(FILE+MOUNTED, 1))
	listing(b, True)

	b.send(b"M23 "+NAME+b"\n")
	require(m.read(FILE) == m.read(LOCKS) == VOLUME)
	opened = bytes(m.cpu.mem_read(FILE, 40))
	before = len(b.disk.transfers)
	b.send(b"M21\n")
	require(ERROR not in b.uart[-1] and m.cpu.mem_read(FILE, 40) == opened)
	require(m.read(LOCKS) == VOLUME and m.read(LOCKS+10, 2) == 1)
	for _ in range(2):
		b.send(b"M22\n")
		require(ERROR not in b.uart[-1] and not m.read(VOLUMES+4))
		require(not m.read(FILE) and not m.read(FILE+MOUNTED, 1))
		require(not m.read(LOCKS) and not m.read(LOCKS+12))
	require(len(b.disk.transfers) == before and b.disk.blocks == v.blocks)
	b.send(b"M21\n")
	b.send(b"M23 "+NAME+b"\n")
	require(m.read(FILE) == m.read(LOCKS) == VOLUME)
	# Supply a stale generation, never a service result. The failed
	# reader must not lock every subsequent mount until a reset.
	m.write(FILE+4, m.read(FILE+4, 2)^1, 2)
	before = len(b.disk.transfers)
	b.send(b"M21\n")
	require(b.uart[-1].count(ERROR) == 1 and m.read(FILE) == VOLUME)
	b.send(b"M22\n")
	require(b.uart[-1].count(ERROR) == 1 and not m.read(FILE) and not m.read(LOCKS))
	require(not m.read(VOLUMES+4) and not m.read(FILE+MOUNTED, 1))
	require(len(b.disk.transfers) == before)
	b.send(b"M21\n")
	b.send(b"M23 "+NAME+b"\n")
	require(ERROR not in b.uart[-1] and m.read(FILE) == m.read(LOCKS) == VOLUME)
	require(b.disk.blocks == v.blocks)
	b.check()
	return dict(boots=1, swaps=1, invalid_mounts=1, selected_mounts=1, releases=2, stale_releases=1)


def refuse_directory(sections, entries, clusters):
	v = card(ORIGINAL, clusters=clusters)
	root = bytearray(v.blocks[v.root])
	root[64:96] = short_entry(b"EMPTY      ", 6, 0, 16)
	v.blocks[v.root] = bytes(root)
	fat = bytearray(v.blocks[v.first])
	link(fat, v.fat, 6, 0xfffffff)
	v.blocks[v.first] = v.blocks[v.first+v.width] = bytes(fat)
	v.blocks[v.data+4] = bytes(512)
	b = boot(sections, entries, v)
	before = len(b.disk.transfers)
	b.send(b"M30 EMPTY\n")
	require(b.uart[-1].count(ERROR) == 1 and b.requests == [(30, b"EMPTY")])
	require(not b.visits["q5_fat_unlink"] and not any(w for w, *_ in b.disk.transfers[before:]))
	require(b.disk.blocks == v.blocks and not b.m.read(FILE) and not b.m.read(LOCKS))
	b.send(b"M20\n")
	require(b"EMPTY\r\n" in b.uart[-1] and NAME+b"\r\n" in b.uart[-1])
	b.check()
	return dict(boots=1, refused_directories=1)


def verify(sections, entries):
	total = Counter()
	for clusters in (1000, 5000, 90000):
		total.update(swap(sections, entries, clusters))
		total.update(refuse_directory(sections, entries, clusters))
	return dict(total)
