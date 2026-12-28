"""Count original block starts reached during direct tests of incomplete functions."""
import csv
from io import StringIO
from pathlib import Path

import unicorn as uc

from machine import FLASH, require
from progress import PARTIAL

REPORT = Path("docs/F103-partial-blocks.csv")


def layout(index):
	"""Use the atlas block boundaries. Never include the unassigned prefix."""
	result = {"q5_"+f["name"]: tuple(sorted(f["blocks"])) for f in index["functions"]
		if f["name"] and "q5_"+f["name"] in PARTIAL}
	require(result.keys() == PARTIAL.keys())
	require(all(starts and starts[0] >= 0x8000 for starts in result.values()))
	return result


def observe(pair, starts, test):
	"""A visited PC records reachability only, even when a test supplies the next call."""
	hits = set()
	wanted = {FLASH+offset for blocks in starts.values() for offset in blocks}
	cpu = pair.original.cpu

	def mark(cpu, pc, width, unused):
		if pc in wanted:
			hits.add(pc-FLASH)

	hooks = [cpu.hook_add(uc.UC_HOOK_CODE, mark, None, FLASH+s[0], FLASH+s[-1]) for s in starts.values()]
	try:
		test(pair)
	finally:
		for hook in hooks:
			cpu.hook_del(hook)
	# Count a procedure only in suites which tested it directly. The entry
	# of an intercepted dependency may just have transferred to a test stub.
	return {key: sorted(hits.intersection(starts[key])) for key in pair.counts.keys() & starts.keys()}


def render(index, runs):
	stream = StringIO()
	writer = csv.writer(stream, lineterminator="\n")
	writer.writerow(("File offset", "Name", "Mapped block starts", "Observed in direct suites",
		"Unobserved", "Unobserved offsets", "Suites with direct calls"))
	entries = {"q5_"+f["name"]: f["entry"] for f in index["functions"] if f["name"]}
	for key, starts in sorted(layout(index).items(), key=lambda row: entries[row[0]]):
		suites = sorted(name for name, trace in runs.items() if key in trace)
		hits = {offset for name in suites for offset in runs[name][key]}
		require(entries[key] in hits and hits.issubset(starts), key)
		missed = sorted(set(starts)-hits)
		writer.writerow((f"0x{entries[key]:05x}", key[3:], len(starts), len(hits), len(missed),
			" ".join(f"0x{offset:05x}" for offset in missed), " ".join(suites)))
	return stream.getvalue()
