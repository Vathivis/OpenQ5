# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Compare visible F103 callers and their C rewrites with the same OpenQ5 operations."""
from argparse import ArgumentParser
from collections import Counter
import csv
from hashlib import sha256
from pathlib import Path
import sys

sys.path.insert(1, str(Path(__file__).resolve().parents[1]))

import build
from cold_start import GUARDS
import display_mapped_actions
import display_mapped_dialogs
from machine import require
import mapped_browser_test
from mapped_commands import ROUTES
import mapped_commands_test
import mapped_fatal_test
from mapped_jobs import CONFIG_FILE, FATAL, FIRST, JOBS, MOUNT, PRINT_SETUP, REMOVE, MappedJobs
import mapped_jobs_test
import mapped_profile_test
import mapped_setup_test
from service_coverage import GROUPS
from storage_replies import SITES

# Digest of the original Q5 2.5 *application only*, from file offset 0x8000.
APPLICATION_SHA = "e6606f0c59f355af951354e9a5aa8ca16db63853f1d2b01a7950b2481b166755"


def reference(path):
	with path.open("rb") as stream:
		stream.seek(FIRST)
		body = stream.read()
	require(len(body) == 472082-FIRST and sha256(body).hexdigest() == APPLICATION_SHA,
		"Expected the mapped part of the standard Q5 2.5 F103 application")
	with Path("docs/F103.csv").open(newline="", encoding="utf-8") as stream:
		offsets = {"q5_"+r["Name"]: int(r["File offset"], 0) for r in csv.DictReader(stream)}
	require(len(offsets) == 962 and FIRST <= min(offsets.values()) <= max(offsets.values()) < FIRST+len(body))
	# Test helpers use file offsets. The padding is never mapped by any adapter.
	return bytes(FIRST)+body, offsets


def check_coverage(calls):
	expected = {pc for sites in GROUPS.values() for pc in sites}
	require(len(GROUPS) == 16 and len(expected) == 27 and calls.keys() == expected,
		"Unexpected mapped call sites", calls.keys() ^ expected)
	require(all(value > 0 for value in calls.values()), "Missing operation", calls)
	return {label: sum(calls[pc] for pc in sites) for label, sites in GROUPS.items()}


def commands(sections, entries, raw, offsets):
	counts = mapped_commands_test.verify(sections, entries, raw, offsets)
	return {pc: counts[key] for pc, key in ROUTES.items()}


def run(reference_file):
	raw, offsets = reference(reference_file)
	root = build.OUT/"mapped_services"
	build.OUT = root
	archive, owners = build.compile_sources()
	require(owners.keys() == offsets.keys())
	calls = Counter()

	def link(name, **options):
		build.OUT = root/name
		build.OUT.mkdir(exist_ok=True)
		sections, entries, imports = build.link_test(archive, owners, application=True,
			provider=build.SERVICE_MAIN, **options)
		require(not imports and entries.keys() == offsets.keys())
		return sections, entries

	sections, entries = link("services")
	args = sections, entries, raw, offsets
	sites = commands(*args)
	calls.update(sites)
	print("PASS command callers", len(sites), "sites", sum(sites.values()), "returns", flush=True)
	for site, test in ((CONFIG_FILE, mapped_jobs_test), (CONFIG_FILE, mapped_profile_test),
			(FATAL, mapped_fatal_test)):
		result = test.verify(*args)
		calls[JOBS[site][0]] += result["calls"]
		print("PASS", test.__name__, result, flush=True)
	scans = mapped_browser_test.verify(*args)
	calls.update({JOBS[site][0]: count for site, count in scans["requests"].items()})
	print("PASS browser", scans, flush=True)
	for name, check in (("normal", mapped_setup_test.standard), ("cold", mapped_setup_test.cold)):
		if name == "cold":
			sections, entries = link("cold", **GUARDS, cold_start=True, inspect_job=True,
				guard_selection=True, inspection_panel=True)
		routes = MappedJobs(raw, offsets)
		setup = check(sections, entries, routes)
		calls[JOBS[PRINT_SETUP][0]] += routes.calls[PRINT_SETUP]
		print("PASS setup", name, setup, flush=True)

	sections, entries = link("protected", **GUARDS, panel_temperatures=True)
	actions = display_mapped_actions.verify(sections, entries, raw, offsets)
	calls[JOBS[MOUNT][0]] += actions["mounts"]
	calls[JOBS[REMOVE][0]] += actions["releases"]
	print("PASS actions", actions, flush=True)

	# Only this comparison link keeps the original unguarded dialog continuation.
	sections, entries = link("dialog", panel_guards=False, confirm_recovery=True)
	dialogs = display_mapped_dialogs.verify(sections, entries, raw, offsets)
	calls.update({SITES[site]: count for site, count in dialogs["requests"].items()})
	print("PASS dialogs", dialogs, flush=True)
	operations = check_coverage(calls)
	print("PASS", len(calls), "direct sites,", len(operations), "OpenQ5 operations", operations)
	return calls


if __name__ == "__main__":
	parser = ArgumentParser(description=__doc__)
	parser.add_argument("reference", type=Path, help="Local unmodified standard Q5 F103 Robin_nano.bin")
	run(parser.parse_args().reference)
