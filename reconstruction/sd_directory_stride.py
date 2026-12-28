"""Separate rejected boot sectors from explicitly supplied invalid volume state."""
from itertools import product

from machine import require
from sd_allocation import END, sectors
from sd_blocks import DIR, LOCKS, VOLUME, header, intercept
from sd_files import link
from sd_list import opendir, readdir
from sd_mkdir import mkdir
from sd_names import NAME_SERVICES, PATH, SHORT, conversion, directory, short_entry
from sd_open import boot_volume, opened, prepare
from sd_remove import unlink
from sd_rename import rename

PARTS = b"1:/PARTS"
ROOT = short_entry(b"PARTS      ", 2, 0, 16).ljust(512, b"\0")


def mount_errors(pair):
	# A fresh mount rejects the cluster size before looking up any name.
	for clusters, start, size in product((1000, 5000, 90000), (0, 2048), (0, 3, 7, 255)):
		_, blocks = boot_volume(clusters, partition=start)
		sector = bytearray(blocks[start])
		sector[13] = size
		blocks[start] = bytes(sector)
		for operation in (opened, opendir, mkdir, rename, unlink):
			card = prepare(pair, bytes(52), blocks)
			require(operation(pair) == 13, clusters, start, size, operation.__name__)
			m = pair.original
			require(not m.read(VOLUME, 1) and not m.read(LOCKS) and card == blocks)
			require([e[2] for e in m.events if e[0] == "read"] == ([0, start] if start else [0]))
			require(not any(e[0] == "write" for e in m.events))


def calls(pair, kind, blocks, failure, expected, reads):
	# Bypass mounting only for this direct comparison. The chain is finite.
	operations = ["fat_find", "fat_create_entry", "directory_read"]
	if kind == 3:
		operations.append("fat_walk")
	else:
		operations.extend(("directory_open", "fat_unlink"))
	for operation in operations:
		card = prepare(pair, header(kind, size=0, entries=4000), blocks, fail=failure)
		if kind == 3:
			pair.write(VOLUME+40, 2)
		pair.write(DIR, directory(2))
		pair.write(SHORT, b"TEST    GCO\0")
		if operation == "fat_walk":
			pair.write(PATH, b"/\0")
			result = pair.call(operation, DIR, PATH, results=1)
			require(not pair.original.read(DIR+20))
		elif operation == "directory_read":
			result = readdir(pair, 0)
		elif operation == "directory_open":
			result = opendir(pair, PARTS)
			require(not pair.original.read(DIR))
		elif operation == "fat_unlink":
			result = unlink(pair, PARTS)
		else:
			result = pair.call(operation, DIR, results=1)
		require(result == expected, operation, kind, result, expected)
		m = pair.original
		extra = [74] if operation in ("directory_open", "fat_unlink") else []
		require([e[2] for e in m.events if e[0] == "read"] == extra+reads, operation, m.events)
		require(not any(e[0] == "write" for e in m.events))
		require(not m.read(LOCKS) and not m.read(VOLUME+4, 1) and card == blocks)


def zero_stride(pair):
	# These links put the second lookup in a different sector for every FAT.
	# FAT12 cluster 682 also splits its own two bytes between sectors.
	for kind, second in ((1, 682), (2, 513), (3, 257)):
		reads = [10, 11, 12] if kind == 1 else [10, 12]
		for terminal in (0, 1, 4000, END):
			fat = bytearray(1536)
			link(fat, kind, 2, second)
			link(fat, kind, second, terminal)
			blocks = {74: ROOT, **sectors(fat, 10)}
			calls(pair, kind, blocks, None, 2, reads)
			if terminal == END:
				for i, sector in enumerate(reads):
					calls(pair, kind, blocks, ("read", sector), 1, reads[:i+1])
	# No entries, or no fixed root capacity. The empty path still clears the entry.
	for offset, size in ((24, 4), (8, 2)):
		prepare(pair, header(), {})
		pair.write(VOLUME+offset, 0, size)
		pair.write(DIR, directory())
		pair.write(PATH, b"\0")
		require(pair.call("fat_walk", DIR, PATH, results=1) == 2)
		require(not pair.original.read(DIR+20) and not pair.original.events)


def verify(pair):
	pair.reset()
	with intercept(pair, *NAME_SERVICES):
		conversion(pair)
		mount_errors(pair)
		zero_stride(pair)
