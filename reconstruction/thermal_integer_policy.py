"""Separate historical and strict expectations for the OpenQ5 integer input policy."""
from collections import Counter

from machine import require
from profile_provider_test import test_card
from thermal_provider_fields import FIELDS, Lines, entry

INTEGER = {field.key: field for field in FIELDS if field.kind in ("B", "b", "I")}
# Old behavior on the earlier replacement. These are isolated parser
# inputs. They are never used as motion or heater settings.
PREVIOUS = (
	("STEPPER_HIGH_DELAY", b"\r-1", 0xffffffff),
	("cfg_filament_load_speed", b"\v-1", 0xffffffff),
	("cfg_filament_unload_speed", b"\f-1", 0xffffffff),
	("EXT0_HEAT_MANAGER", b"\r-4294967295", 1),
	("X_HOME_DIR", b"++3", 3),
	("Y_HOME_DIR", b"- 3", -3),
	("Z_HOME_DIR", b"-+3", -3),
)
CARDS = ((1024, 1), (7000, 2), (70000, 2))


def line(key, text):
	return b">"+key.encode()+b" \t: "+text+b"\r\n"


def set_value(ui, field, value):
	data = field.packed(value)
	ui[field.ui:field.ui+len(data)] = data


def card(sections, entries, provider, data, ui, clusters, kind):
	result = test_card(sections, entries, provider, bytes(data), clusters, kind)
	require(result == (bytes(ui), bytes(2048), 0, []), clusters, kind)


def compare_policy(sections, entries, *, strict):
	# A valid line supplies a nonzero guard before each malformed input.
	# In strict mode only the guard may survive. The old expectation can
	# be run explicitly against the previous test link.
	provider = entry("openq5_resume")
	cases = Lines(sections, entries)
	combined, expected = bytearray(), bytearray(0x400)
	for key, bad, old in PREVIOUS:
		field = INTEGER[key]
		value = 7 if strict else old
		record = line(key, bad)
		if strict:
			cases.apply(record)
		else:
			cases.apply(record, field, old)
		data = line(key, b"7")+record
		ui = bytearray(0x400)
		set_value(ui, field, value)
		card(sections, entries, provider, data, ui, 7000, 2)
		combined.extend(data)
		set_value(expected, field, value)
	for clusters, kind in CARDS:
		card(sections, entries, provider, combined.rstrip(b"\r\n"), expected, clusters, kind)
	return dict(strict=strict, isolated=cases.total, cards=len(PREVIOUS)+len(CARDS))


def verify(sections, entries, directory=None):
	replay = compare_policy(sections, entries, strict=True)
	require(Counter(f.kind for f in INTEGER.values()) == {"b": 3, "B": 46, "I": 7})
	provider = entry("openq5_resume")
	cases = Lines(sections, entries)
	negative_files, positive_files = bytearray(), bytearray()
	guards, accepted = bytearray(0x400), bytearray(0x400)
	for key, field in INTEGER.items():
		first = line(key, b"+007")
		set_value(guards, field, 7)
		negative_files.extend(first)
		cases.apply(first, field, 7)
		for text in (b"3", b" +01", b"\t+42", b"0000", b"0012"):
			cases.apply(line(key, text), field, int(text))
		if field.kind == "b":
			cases.apply(line(key, b"-0"), field, 0)
			cases.apply(line(key, b"-001"), field, -1)
		value = {"b": -128, "B": 255, "I": 0xffffffff}[field.kind]
		record = line(key, str(value).encode())
		cases.apply(record, field, value)
		set_value(accepted, field, value)
		positive_files.extend(record)
		invalid = [b"", b"+", b"-", b"+-3", b"-+3", b"++3", b"--3", b"++", b"-+", b"+-",
			b"+.5", b".5", b"+x", b"+#3", b"+\x803", b"\x7f3"]
		for sep in (b" ", b"\t", b"\r", b"\v", b"\f"):
			invalid.extend((b"+"+sep+b"3", b"-"+sep+b"3"))
			if sep not in (b" ", b"\t"):
				invalid.extend((sep+b"3", sep+b"+3", sep+b"-3"))
		if field.kind != "b":
			invalid.extend((b"-0", b"-1", b"-4294967295"))
		for text in invalid:
			record = line(key, text)
			cases.apply(record)
			negative_files.extend(record)
	for clusters, kind in CARDS:
		card(sections, entries, provider, negative_files, guards, clusters, kind)
		card(sections, entries, provider, positive_files, accepted, clusters, kind)
	return dict(replay=replay, fields=len(INTEGER), rejected=cases.total-cases.accepted,
		accepted=cases.accepted, files=2*len(CARDS))
