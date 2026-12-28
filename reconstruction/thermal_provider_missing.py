"""Classify uncovered profile lines and check the current service reader in RAM and FAT."""
from collections import Counter
import csv
from pathlib import Path
import re

from machine import FLASH, require
from profile_provider_test import test_card
from sd_profile import read_config
from thermal_provider_fields import FIELDS, Lines, entry

LIST = Path(__file__).with_name("thermal_missing_settings.tsv")
SCREEN = "cfg_screen_overturn_180"
TAIL = {
	"cfg_cloud_port", "cfg_insert_det_module", "cfg_filament_det_trigger_level",
	"FEATURE_TWO_XSTEPPER", "FEATURE_TWO_YSTEPPER", "FEATURE_TWO_ZSTEPPER",
	"cfg_multiple_language", "Z_PROBE_ON_HIGH", "cfg_Standby_mode", "cfg_Standby_gap_time",
	"cfg_G33_delta_radius", "cmd_delta_crazy", "cmd_delta_normal", "cfg_hardware_test_enable",
	"message_version", "message_board", "message_type",
	*(f"EXT{i}_{axis}_OFFSET" for i in range(2) for axis in "XYZ"),
	*(f"cfg_set_{material}_{part}_temp" for material in ("abs", "pla") for part in ("bed", "nozzle")),
	*(f"cfg_endstop_high_diff{i}" for i in range(1, 4))
}
EXTRA = {
	"setmenu_func3_display": 0x6df0c, "setmenu_func3:": 0x6df44,
	"cfg_wifi_mode:": 0x6e1c0, "cfg_wifi_ap_name:": 0x6e1d0, "cfg_wifi_key_code:": 0x6e1e4,
	"cfg_cloud_enable:": 0x6e1f8, "cfg_wifi_cloud_host:": 0x6e20c,
}
TYPES = {
	"decimal": (rb"[0-9]+", b"2"),
	"pair": (rb"[0-9]+,[0-9]+", b"91,92"),
	"script": (rb"[ -~]+", b"M105;"),
	"color": (rb"0x[0-9A-Fa-f]{6}", b"0x123456"),
}
SPLIT = re.compile(rb"([:\t ]+)")
CARDS = ((1024, 1), (7000, 2), (70000, 2))


def rows():
	with LIST.open(encoding="utf-8", newline="") as stream:
		items = list(csv.DictReader(stream, delimiter="\t"))
	require(len({x["key"] for x in items}) == len(items) == 42)
	require(Counter(x["type"] for x in items) == dict(decimal=13, pair=5, script=16, color=8))
	return items


def prefix(row):
	return b">"+row["key"].encode()+(b":" if row["type"] in ("pair", "script") else b"")


def mapped(raw, items):
	# A literal is evidence of spelling only. None of the 37 strings has
	# a full absolute pointer anywhere in the mapped application.
	region = raw[0x8004:]
	observed = 0
	for row in items:
		key = prefix(row)
		offset = row["literal"]
		if offset == "-":
			require(key not in region, key)
		else:
			at = int(offset, 16)
			require(region.count(key+b"\0") == 1 and raw.startswith(key+b"\0", at), key)
			require((FLASH+at).to_bytes(4, "little") not in region, key)
			observed += 1
	require(observed == 37)
	for name, at in EXTRA.items():
		require(raw.startswith(b">"+name.encode()+b"\0", at), name)
	return observed


def profile(data, items):
	lines = data.splitlines(keepends=True)
	active = Counter()
	verbatim = []
	for line in lines:
		if line.startswith(b">"):
			active[SPLIT.split(line[1:], 1)[0].decode("ascii")] += 1
	keys = {f.key for f in FIELDS}
	gaps = {row["key"] for row in items}
	require(len(keys) == 111 and len(TAIL) == 30 and len(keys & TAIL) == 0)
	require(len(active) == 176 and active.total() == 177 and active[SCREEN] == 2)
	require(keys <= active.keys() and len(active.keys() & TAIL) == 22)
	require(active.keys() - keys - TAIL - {SCREEN} == gaps)
	require(not any(k.rstrip(":") in active for k in EXTRA))
	for row in items:
		line = lines[int(row["line"])-1]
		key, sep, value = SPLIT.split(line[1:].partition(b"#")[0].strip(), 1)
		require(line.startswith(prefix(row)) and key.decode() == row["key"])
		require((sep == b":") == (row["type"] in ("pair", "script")))
		require(len(value) == int(row["bytes"]) and re.fullmatch(TYPES[row["type"]][0], value))
		if row["type"] == "script":
			require(b";" in value)
		verbatim.append(line)
	return verbatim


def verify(sections, entries, directory=None):
	items = rows()
	synthetic = []
	for row in items:
		key = prefix(row)
		sep = b"" if key.endswith(b":") else b"\t"
		synthetic.append(key+sep+TYPES[row["type"]][1]+b"\r\n")
	# No display transform, command execution or network operation is involved.
	extras = [b">"+name.encode()+(b"" if name.endswith(":") else b" ")+b"2\n" for name in EXTRA]
	screen = [b">cfg_screen_overturn_180:0xEE\n", b">cfg_screen_overturn_180 1\n"]
	observed = None
	verbatim = []
	if directory is not None:
		from mesh_build import source, stock
		observed = mapped(stock(directory, source[0]), items)
		verbatim = profile(read_config(directory), items)
	cases = Lines(sections, entries)
	adapter = entry("openq5_resume")
	empty = bytes(0x400), bytes(2048), 0, []
	for line in synthetic+extras+screen+verbatim:
		# The isolated scalar provider gets nonzero guards in the live
		# block. The FAT run also calls the 31-key mapped fragment.
		cases.apply(line)
		require(test_card(sections, entries, adapter, line) == empty, line.split(b":", 1)[0])
	count = cases.total
	for group in (synthetic+extras+screen, verbatim):
		if not group:
			continue
		for clusters, kind in CARDS:
			data = b"".join(group).rstrip(b"\r\n")
			require(test_card(sections, entries, adapter, data, clusters, kind) == empty)
			count += 1
	return dict(profile_lines=len(verbatim), literals=observed, isolated=cases.total, cards=count)
