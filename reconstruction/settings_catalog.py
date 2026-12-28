"""Cross-check SD key names in the supplied profile, visible data and both parsers."""
from collections import defaultdict
from contextlib import ExitStack
import csv
from io import StringIO
import re

import unicorn as uc

from machine import FLASH, REGS, require
from sd_config_tail import FILE, LINE, MISSING, fragments

MARKER = re.compile(rb">([0-9A-Za-z_]{3,48})(:0?)?\0")
FIELD = re.compile(rb"^>([0-9A-Za-z_]+)(?=\s|:|$)")


def embedded(machine, index):
	"""Keep only aligned, terminated markers in uncovered application data."""
	items = {}
	for lo, hi, kind in index["ranges"]:
		if kind != "unknown":
			continue
		require(0x8000 <= lo < hi <= index["size"])
		data = bytes(machine.cpu.mem_read(FLASH+lo, hi-lo))
		for match in MARKER.finditer(data):
			offset = lo+match.start()
			if offset % 4:
				continue
			name = match[1]
			require(name not in items, "Duplicate setting marker", name)
			items[name] = offset, match[0][:-1]
	return items


def looked_up(pair, items):
	"""Trace the actual search arguments on an empty, already framed line."""
	pair.reset()
	seen = {m: [] for m in pair.machines}

	def lookup(u, pc, size, m):
		line, key = (u.reg_read(reg) for reg in REGS[:2])
		require(line == LINE)
		if m is pair.original:
			require(FLASH+0x8000 <= key)
		value = m.string(key)
		match = MARKER.fullmatch(value+b"\0")
		require(match is not None)
		name = match[1]
		offset, expected = items[name]
		require(value == expected)
		if m is pair.original:
			require(key == FLASH+offset)
		seen[m].append(name)

	with fragments(pair) as view, ExitStack() as cleanup:
		for m in pair.machines:
			symbol = "q5_string_find"
			pc = FLASH+pair.offsets[symbol] if m is pair.original else pair.entries[symbol]
			cleanup.callback(m.cpu.ctl_flush_tb)
			hook = m.cpu.hook_add(uc.UC_HOOK_CODE, lookup, m, pc, pc)
			cleanup.callback(m.cpu.hook_del, hook)
			m.cpu.ctl_flush_tb()
		require(view.call("config_line_tail", FILE, LINE, 0, results=1, limit=500000) == MISSING)
	order = seen[pair.original]
	require(order == seen[pair.rewrite] and len(order) == len(set(order)) == 31)
	return {name: i for i, name in enumerate(order, 1)}


def describe(data, items, order):
	# Line numbers and whether the marker matched are useful. Discard values
	# and comments, including any network settings, from the report.
	lines = defaultdict(list)
	for number, raw in enumerate(data.splitlines(), 1):
		line = raw.lstrip()
		if not line.startswith(b">"):
			continue
		match = FIELD.match(line)
		require(match is not None, "Unrecognized key at line", number)
		name = match[1]
		marker = items.get(name)
		lines[name].append((number, marker is not None and line.startswith(marker[1])))
	stream = StringIO()
	writer = csv.writer(stream, lineterminator="\n")
	writer.writerow(("Key", "Profile lines", "Marker file offset", "Marker suffix",
		"Lines matching marker", "Search order in visible parser"))
	for name in sorted(items.keys() | lines.keys()):
		hits = lines.get(name, ())
		offset, marker = items.get(name, (None, b""))
		writer.writerow((name.decode("ascii"), " ".join(str(n) for n, _ in hits),
			f"0x{offset:05x}" if offset is not None else "", marker[1+len(name):].decode("ascii"),
			" ".join(str(n) for n, ok in hits if ok), order.get(name, "")))
	stats = dict(profile=len(lines), records=sum(map(len, lines.values())), markers=len(items),
		shared=len(lines.keys() & items.keys()), searched=len(order), searched_in_profile=len(lines.keys() & order.keys()))
	return stream.getvalue(), stats


def verify(pair, index, profile):
	items = embedded(pair.original, index)
	order = looked_up(pair, items)
	report, stats = describe(profile, items, order)
	require(stats == dict(profile=176, records=177, markers=182, shared=167, searched=31, searched_in_profile=23), stats)
	return report, stats
