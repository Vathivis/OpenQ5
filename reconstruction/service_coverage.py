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

# Group only by the branch operands of the 27 visible instructions.
# The inferred names describe requests, not recovered service bodies.
GROUPS = {
	"Poll print controls": (0x10478, 0x28ed2),
	"Record command": (0x105fa, 0x10ac4),
	"End recording": (0x10602, 0x10990),
	"List files": (0x12cda,),
	"Mount": (0x12ce8, 0x16ad4, 0x4fc8e),
	"Release": (0x12cf6, 0x4fc82),
	"Select": (0x12d46, 0x25a40, 0x25a68),
	"Start": (0x12d7e, 0x25a50),
	"Pause": (0x12dbc,),
	"Report progress": (0x12de0,),
	"Start recording": (0x12df8,),
	"Remove file": (0x12e10,),
	"Start by name": (0x12e28,),
	"Fatal stop": (0x29b38,),
	"Read configuration": (0x3f6f8,),
	"Scan directory": (0x46c02, 0x4711c, 0x4794c),
}


# Names of the OpenQ5 operations that implement these requests offline.
# The separate constructor is indirect. It has no recovered service body.
OPERATIONS = {
	"Poll print controls": "openq5_job_poll",
	"Record command": "openq5_write_record",
	"End recording": "openq5_end_record",
	"List files": "openq5_list_files",
	"Mount": "openq5_mount_card",
	"Release": "openq5_release_card",
	"Select": "openq5_select_job",
	"Start": "openq5_start_job",
	"Pause": "openq5_pause_job",
	"Report progress": "openq5_report_progress",
	"Start recording": "openq5_begin_record",
	"Remove file": "openq5_remove_file",
	"Start by name": "openq5_start_named",
	"Fatal stop": "openq5_abort_print",
	"Read configuration": "openq5_read_settings",
	"Scan directory": "openq5_browse",
}


def check_replacements(symbols, provider, drain):
	"""Check the service link and both calling paths without a firmware archive."""
	require(GROUPS.keys() == OPERATIONS.keys())
	require(len(OPERATIONS) == len(set(OPERATIONS.values())) == 16)
	missing = [name for name in OPERATIONS.values() if not symbols.get(name)]
	require(not missing, "Unlinked service operations", missing)
	direct = {pc for sites in GROUPS.values() for pc in sites}
	separate = set(sd_record_service.SITES[sd_record_service.DRAIN_RECORD])
	indirect, = (pc for pc, stage, _, _ in cases() if stage == board_link.CONSTRUCTOR)
	require(len(direct) == 27 and indirect not in direct and len(separate) == 2)
	expected = (direct - separate) | {indirect}
	require(set(drain) == separate, "Unexpected drain sites", set(drain) ^ separate)
	require(set(provider) == expected, "Unexpected reset sites", set(provider) ^ expected)
	require(all(n > 0 for n in (*provider.values(), *drain.values())))
	return dict(operations=len(OPERATIONS), direct_from_reset=len(direct - separate),
		separate_drain=len(separate), constructor_visits=provider[indirect])


def target_groups(index):
	targets = {pc: target for f in index["functions"] for pc, target, kind in f["calls"]
		if kind == "call" and target is not None and 0 <= target < 0x8000}
	labels = {pc: label for label, sites in GROUPS.items() for pc in sites}
	require(labels.keys() == targets.keys() and len(labels) == sum(map(len, GROUPS.values())))
	require(len(set(targets.values())) == len(GROUPS), "Unexpected number of service destinations")
	for label, sites in GROUPS.items():
		require(len({targets[pc] for pc in sites}) == 1, "Different branch destinations", label)
	return labels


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


def render(index, direct, board, provider, drain):
	"""Cover every indexed outgoing direct call, plus the third constructor."""
	names = {pc: f["name"] for f in index["functions"] for pc, target, kind in f["calls"]
		if kind == "call" and target is not None and 0 <= target < 0x8000}
	rows = list(cases())
	sites = {pc for pc, _, _, _ in rows}
	indirect, = (pc for pc, stage, _, _ in rows if stage == board_link.CONSTRUCTOR)
	groups = target_groups(index)
	groups[indirect] = "Third constructor"
	require(indirect not in names and len(rows) == len(sites))
	require(sites == names.keys() | {indirect}, "Unmatched service sites", sites ^ (names.keys() | {indirect}))
	require(set(direct) | set(board) == sites, "Unexpected or missing service replies")
	require(set(drain) == set(sd_record_service.SITES[sd_record_service.DRAIN_RECORD]))
	require(set(provider) == sites - set(drain), "Missing or unexpected C service caller")
	header = Path("src/f103/boundaries.h").read_text(encoding="utf-8")
	interfaces = re.findall(r"^\t(OPENQ5_\w+)(?: = 1)?,?$", header, re.M)
	require({stage for _, stage, _, _ in rows} == set(range(1, len(interfaces)+1)))
	stream = StringIO()
	writer = csv.writer(stream, lineterminator="\n")
	writer.writerow(("File offset", "Caller", "Kind", "C interface", "Request", "Target group", "Test",
		"Direct test replies", "Serial test replies", "OpenQ5 provider visits from reset",
		"Separate drain frame visits", "Original service body"))
	for pc, stage, suite, detail in sorted(rows):
		counts = board if suite == "board_card" else direct
		require(counts.get(pc, 0) > 0, "Untested request", hex(pc), suite)
		writer.writerow((f"0x{pc:05x}", names.get(pc, "run_constructors"),
			"indirect" if pc == indirect else "direct", interfaces[stage-1], detail, groups[pc],
			f"reconstruction/{suite}.py", direct.get(pc, 0), board.get(pc, 0), provider.get(pc, 0),
			drain.get(pc, 0), "missing"))
	return stream.getvalue()
