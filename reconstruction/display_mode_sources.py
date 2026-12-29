"""Identify stores to the hardware test flag before any display override."""
from contextlib import contextmanager
from random import Random

import unicorn as uc

from display_hardware_mode import KEY, MODE, UI
from machine import require
from profile_provider_test import stock_lines, test_card
import sd_config_defaults as saved
import sd_config_init as boot
from sd_profile import read_config
import settings_catalog as keys
from thermal_display_settings import FIELDS as DISPLAY
from thermal_provider_fields import FIELDS, Lines, entry


@contextmanager
def observe(machine):
	values = []

	def store(u, kind, address, width, value, arg):
		if address <= MODE < address+width:
			values.append((address-MODE, width, value >> (8*(MODE-address)) & 255))

	hook = machine.cpu.hook_add(uc.UC_HOOK_MEM_WRITE, store, None, MODE-7, MODE)
	try:
		yield values
	finally:
		machine.cpu.hook_del(hook)


def startup(pair):
	with observe(pair.original) as arm, observe(pair.rewrite) as linked:
		with pair.intercept("nv_read", "nv_write"), boot.traces(pair):
			before = pair.counts.copy()
			boot.defaults(pair, Random(0x3f30a))
			count = (pair.counts-before).total()
			require(count == 72 and arm == linked == [(0, 1, 0)]*count)
			arm.clear()
			linked.clear()
			before = pair.counts.copy()
			saved.fields(pair, Random(0x3d8f8))
			restores = (pair.counts-before).total()
			require(restores == 126 and not arm and not linked)
	return count, restores


CASES = (
	(b"# "+KEY+b" 1", (1,)), (b";"+KEY+b" 1", (1,)), (b" "+KEY+b" 1", (1,)),
	(b">cfg_Standby_mode 0 # "+KEY+b" 1", (1,)), (b">message_board:tag "+KEY+b" 1", (1,)),
	(KEY[1:]+b" 1", ()), (KEY.upper()+b" 1", ()), (KEY+b"d 1", (0,)),
	(KEY+b"1", (1,)), (KEY+b" 0 "+KEY+b" 1", (0,)), (KEY+b" 1\n"+KEY+b":1", (1, 0)),
	(KEY+b" 0\n"+KEY+b" 1", (0, 1)), (KEY+b" 2 5 7", (1,)), (KEY+b" -255", (1,)),
)


def other_lines(items, names):
	for name in sorted(names):
		if name == KEY[1:]:
			continue
		prefix = items[name][1] if name in items else b">"+name
		if prefix.endswith(b":0"):
			yield prefix+b"x01\n"
		elif name.startswith(b"cfg_endstop_high_diff"):
			yield prefix+b"1,1\n"
		else:
			yield prefix+b" 1\n"


def verify_origins(pair, index, directory):
	resets, transfers = startup(pair)
	items = keys.embedded(pair.original, index)
	order = keys.looked_up(pair, items)
	data = read_config(directory)
	regular = {m[1] for line in data.splitlines() if (m := keys.FIELD.match(line.lstrip()))}
	require(len(regular) == 176 and len(items) == 182 and order[KEY[1:]] == 23 and KEY not in data)
	lines = list(other_lines(items, regular | items.keys()))
	require(len(lines) == 190)
	with observe(pair.original) as arm, observe(pair.rewrite) as linked:
		for dataset in (b"".join(lines), data):
			ui = stock_lines(pair, dataset)[0]
			require(not ui[MODE-UI] and not arm and not linked)
		# A matching substring may occur after a comment marker. This
		# tests a supplied line at the fragment, not the absent reader.
		for line, writes in CASES:
			arm.clear()
			linked.clear()
			ui = stock_lines(pair, line+b"\n")[0]
			require(arm == linked == [(0, 1, value) for value in writes])
			require(ui[MODE-UI] == (writes[-1] if writes else 0))
	return dict(resets=resets, transfers=transfers, other_keys=len(lines), profile_lines=len(data.splitlines()),
		profile_occurrences=data.count(KEY), literal_tests=len(CASES), literal_writes=sum(len(w) for _, w in CASES))


def service_fields(sections, entries):
	cases = Lines(sections, entries)
	# Exercise each field with a known accepted value. The existing helper
	# checks the whole data area, including every byte beside the flag.
	with observe(cases.machine) as changes:
		for f in FIELDS:
			cases.apply(f">{f.key} {f.sample}\n".encode(), f, f.sample)
		cases.apply(KEY+b" 1\n")
		cases.pc = entry("openq5_apply_display_setting")
		for f in DISPLAY:
			cases.apply(b">"+f.key.encode()+b":"+f.text(f.sample)+b"\n", f, f.sample)
		cases.apply(KEY+b" 1\n")
		require(not changes and cases.accepted == 130 and cases.total == 132)
	return dict(scalar=len(FIELDS), display=len(DISPLAY), ignored_test_key=2, writes=0)


def service_profile(sections, entries, directory):
	# This provider fixture supplies EEPROM/SPI storage replies. It ends
	# after the read and cannot enter page 30 or request physical output.
	data = read_config(directory)
	require(KEY not in data)
	ui, _, _, _ = test_card(sections, entries, entry("openq5_resume"), data, 70000, 2)
	require(not ui[MODE-UI])
	return dict(profile_lines=len(data.splitlines()), mode=ui[MODE-UI])
