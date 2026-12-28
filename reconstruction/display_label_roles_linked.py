"""Slot-specific English suggestions and their shared display resource identities."""
import csv
from contextlib import ExitStack
import json
from pathlib import Path
from struct import pack
import sys

if __name__ == "__main__":
	sys.dont_write_bytecode = True
	if not Path(__file__).with_name("display_resource_index_linked.py").exists():
		sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "90"))

from display_resource_index_linked import FORMAT_SLOTS, LANGUAGES, check, inventory


ROLE_PATH = Path(__file__).with_name("display_label_roles.csv")
UNASSIGNED = 0x260


def roles(path=ROLE_PATH):
	result = {}
	with path.open(encoding="utf-8", newline="") as stream:
		for row in csv.DictReader(stream):
			slot = int(row.pop("CatalogByte"), 16)
			check(slot not in result, "Duplicate slot", hex(slot))
			check(bool(row["English"]) == (row["Use"] not in ("unset", "unresolved")), hex(slot))
			result[slot] = row
	table = inventory()["catalog_byte_offsets"]
	check(set(result) == set(table) | {UNASSIGNED}, "Catalog coverage")
	check(result[UNASSIGNED]["Use"] == "unset" and UNASSIGNED not in table)
	check({k for k, row in result.items() if row["Use"] == "format"} == FORMAT_SLOTS.keys())
	return result


def by_token(language=None):
	"""Group role references. Do not select one string for conflicting requests."""
	source = roles()
	table = inventory()["catalog_byte_offsets"]
	columns = enumerate(LANGUAGES) if language is None else [(LANGUAGES.index(language), language)]
	result = {}
	for i, lang in columns:
		for slot, fields in table.items():
			offset = fields[i]
			if offset is None:
				continue
			row = result.setdefault(offset, {"slots": {}, "suggestions": []})
			row["slots"].setdefault(slot, []).append(lang)
			english = source[slot]["English"]
			if english and english not in row["suggestions"]:
				row["suggestions"].append(english)
	return dict(sorted(result.items()))


def label_summary():
	rows = roles()
	mapping = by_token()
	return {
		"known": sum(bool(r["English"]) for r in rows.values()),
		"unresolved": sum(r["Use"] == "unresolved" for r in rows.values()),
		"unset": sum(r["Use"] == "unset" for r in rows.values()),
		"identifiers": len(mapping),
		"multiple_slots": sum(len(r["slots"]) > 1 for r in mapping.values()),
		"multiple_suggestions": sum(len(r["suggestions"]) > 1 for r in mapping.values()),
	}


def stage(pair, rows):
	"""Supply independent strings by slot after checking the original token aliases."""
	from display_titles_test import CATALOG
	from machine import SRAM, require

	out = {}
	for slot, row in rows.items():
		if not row["English"]:
			continue
		address = SRAM+0xd000+slot*8
		text = row["English"].encode("ascii")
		require(0 < len(text) < 30 and address+32 <= SRAM+0xf000)
		pair.write(address, text+b"\0")
		pair.write(CATALOG+slot, address)
		out[slot] = text
		pixels = pair.call("gui_text_width", address, results=1)
		bound = 78 if "button" in row["Use"] else 320
		require(0 < pixels <= bound, row, pixels)
		if slot in FORMAT_SLOTS:
			target = SRAM+0xc964
			pair.call("format", target, address, results=1)
			require(pair.rewrite.string(target) == text)
	return out


def titles(pair, rows, text):
	from display_leveling import MENU
	from machine import require

	slots = {1: 0xd8, 2: 0x308, 3: 0x70, 4: 0xa0, 5: 0x78, 6: 0x74, 7: 0x140, 8: 0x2c8,
		9: 0x110, 10: 0x1a4, 12: 0x178, 13: 0x360, 16: 0x228, 17: 0x37c, 21: 0x64,
		22: 0x1fc, 23: 0x254, 24: 0x3e4, 27: 0x3e4, 28: 0, 29: 0x1d0, 31: 0xfc, 32: 0x3d4,
		33: 0x2a4, 34: 0x340}
	pair.write(MENU+0x32, 1, 1)
	for page in range(1, 35):
		pair.write(MENU, bytes((1, page)))
		got = pair.call("menu_segment", 1, results=1)
		require(pair.rewrite.string(got) == text.get(slots.get(page), b""), page)
	# The final page can change the name of an earlier path segment.
	extra = ((3, 10, 0, 0x3b4), (5, 10, 0, 0x398), (6, 10, 0, 0x324),
		(5, 9, 1, 0x10c), (6, 9, 1, 0x10c))
	for first, last, position, slot in extra:
		pair.write(MENU, bytes((first, last)))
		got = pair.call("menu_segment", position, results=1)
		require(pair.rewrite.string(got) == text[slot], first, last)
	require(set(slots.values()) | {r[-1] for r in extra} ==
		{k for k, value in rows.items() if value["Use"].startswith("title")})


def dialogs(pair, text):
	from display_flash_linked import substitute
	from display_leveling import MENU
	from display_network_linked import object_at
	from display_prompts import DIALOG
	from machine import SRAM, require

	# Keep the real window constructor, title, caption, button and GUI storage.
	# Suppress only the full-page color fill between consecutive cases.
	m = pair.rewrite
	pair.write(MENU, 1, 1)
	pair.write(MENU+0x32, 0, 1)
	pair.write(SRAM+0x2268, b"1:/Example.g\0")
	initial = bytes(m.cpu.mem_read(SRAM, 65536))

	def label(slot, field):
		h = m.read(DIALOG+slot, 2)
		if not h:
			return None
		window = object_at(m, h)
		return m.string(object_at(m, m.read(window+field, 2)))

	prompts = {0: 0x2f8, 1: 0x2f4, 2: 0x304, 6: 0x6c, 7: 0x38, 8: 0x40, 9: 0x48, 10: 0x50,
		11: 0x3c, 12: 0x44, 13: 0x4c, 14: 0x54, 15: 0x7c, 16: 0x80, 17: 0x84, 18: 0x94, 19: 0x98, 20: 0x9c}
	with substitute(pair, {"display_clear": lambda m, *_: 0}):
		for kind, prompt in prompts.items():
			pair.write(SRAM, initial)
			pair.call("dialog_screen", kind, limit=1200000)
			require(label(6, 40) == text[prompt], "Prompt", kind)
			confirm = None if kind in (7, 9, 11, 13) else text[0x2fc if kind == 2 else 0x2ec]
			cancel = None if kind in (9, 10, 13, 14, 19, 20) else text[0x300 if kind == 2 else 0x2f0]
			require(label(12, 72) == confirm and label(14, 72) == cancel, "Dialog buttons", kind)
			if kind == 1:
				require(label(10, 40) == b"Example.g")


def exercise(pair):
	from display_bus import lcd, PANEL
	from display_font_profiles_linked import ProfileTables
	from display_leveling import UI
	from display_panel_linked import startup
	from display_shapes import CLIP, DRAW
	from display_titles_test import CATALOG
	from machine import FLASH, require

	rows = roles()
	startup(pair)
	resources = ProfileTables(pair.rewrite, pair.entries)
	with ExitStack() as stack:
		for m in pair.machines:
			stack.enter_context(resources.attach(m, original=m is not pair.rewrite, extra={FLASH+0x26114: b"\0"}))
		stack.enter_context(lcd(pair))
		for lang in LANGUAGES:
			pair.write(CATALOG, bytes(1000))
			pair.write(UI+0x84, lang, 1)
			pair.call("language_labels")
			for token, data in by_token(lang).items():
				for slot in data["slots"]:
					require(pair.rewrite.read(CATALOG+slot) == FLASH+token)
			require(not pair.rewrite.read(CATALOG+UNASSIGNED))
		pair.write(PANEL, 0x9341, 2)
		pair.write(DRAW+16, CLIP)
		pair.write(DRAW, pack("<HH", 0, 0xffff))
		pair.call("desktop_init")
		pair.call("widget_ids_init")
		pair.call("menu_defaults")
		pair.call("text_encoding_default")
		text = stage(pair, rows)
		titles(pair, rows, text)
		dialogs(pair, text)


def self_test(sections, entries):
	from display_panel_linked import Standalone

	pair = Standalone(sections, entries)
	exercise(pair)
	return pair.count


def verify(pair):
	pair.reset()
	exercise(pair)


if __name__ == "__main__":
	if sys.argv[1:] == ["--summary"]:
		print(label_summary())
	elif len(sys.argv) == 1:
		print(json.dumps(by_token(), indent="\t"))
	else:
		raise SystemExit("Expected no arguments for JSON, or --summary")
