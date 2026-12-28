"""Audit supplied replies at instruction offsets in the mapped application."""
import csv
from io import StringIO
from pathlib import Path
import re

import board_link
from machine import require
import sd_command_service
import sd_record_service
import storage_replies

REPORT = Path("docs/F103-services.csv")


def cases():
	for pc, stage in board_link.STOPS.items():
		yield pc, stage, "board_card", "third constructor" if stage == board_link.CONSTRUCTOR else ""
	for code, pc in sd_command_service.SITES.items():
		yield pc, sd_command_service.CARD_COMMAND, "sd_command_service", f"M{code}"
	for stage, sites in sd_record_service.SITES.items():
		suite = "board_card" if stage == sd_record_service.MAIN_RECORD else "sd_record_service"
		for pc, label in zip(sites, ("record", "end (M29)"), strict=True):
			yield pc, stage, suite, label
	for stage, pc in storage_replies.SITES.items():
		yield pc, stage, "storage_replies", ""


def provider_site(machine, stage, pointer):
	"""Identify the mapped caller by its C request, including shared interfaces."""
	if stage == sd_command_service.CARD_COMMAND:
		return sd_command_service.SITES[machine.read(pointer+12)]
	if stage in sd_record_service.SITES:
		return sd_record_service.SITES[stage][machine.read(pointer+8)]
	if stage in storage_replies.SITES:
		return storage_replies.SITES[stage]
	pc, = (pc for pc, value in board_link.STOPS.items() if stage == value)
	return pc


def render(index, direct, board, provider):
	"""Cover every indexed outgoing direct call, plus the third constructor."""
	names = {pc: f["name"] for f in index["functions"] for pc, target, kind in f["calls"]
		if kind == "call" and target is not None and 0 <= target < 0x8000}
	rows = list(cases())
	sites = {pc for pc, _, _, _ in rows}
	indirect, = (pc for pc, stage, _, _ in rows if stage == board_link.CONSTRUCTOR)
	require(indirect not in names and len(rows) == len(sites))
	require(sites == names.keys() | {indirect}, "Unmatched service sites", sites ^ (names.keys() | {indirect}))
	require(set(direct) | set(board) == sites, "Unexpected or missing service replies")
	require(set(provider) <= sites, "Unrecognized C service caller")
	header = Path("src/f103/boundaries.h").read_text(encoding="utf-8")
	interfaces = re.findall(r"^\t(OPENQ5_\w+)(?: = 1)?,?$", header, re.M)
	require({stage for _, stage, _, _ in rows} == set(range(1, len(interfaces)+1)))
	stream = StringIO()
	writer = csv.writer(stream, lineterminator="\n")
	writer.writerow(("File offset", "Caller", "Kind", "C interface", "Request", "Test",
		"Direct test replies", "Serial test replies", "OpenQ5 provider visits from reset", "Original service body"))
	for pc, stage, suite, detail in sorted(rows):
		counts = board if suite == "board_card" else direct
		require(counts.get(pc, 0) > 0, "Untested request", hex(pc), suite)
		writer.writerow((f"0x{pc:05x}", names.get(pc, "run_constructors"),
			"indirect" if pc == indirect else "direct", interfaces[stage-1], detail,
			f"reconstruction/{suite}.py", direct.get(pc, 0), board.get(pc, 0), provider.get(pc, 0), "missing"))
	return stream.getvalue()
