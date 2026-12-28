"""Index F103 panel identifiers without copying data from the firmware or the serial flash."""
from collections import Counter
import json
from pathlib import Path
import re
import sys


LANGUAGES = (1, 2, 3, 6, 7, 10, 12)
# Byte offsets in the label array. These four slots also go to q5_format
# without any variable arguments. Literal percent signs must be escaped.
FORMAT_SLOTS = {0x1c: 28, 0x20: 28, 0x1c8: 10, 0x1cc: 10}
BUTTON, SMALL, INDICATOR = (78, 104), (32, 35), (60, 50)
# The same name can be loaded with different image descriptors.
ICONS = {
	1: (0x25920, 0x25930, 0x2593c, 0x25950),
	2: (0x47f74, 0x47f84, 0x47f98, 0x47fa8, 0x47fb4),
	3: (0x2ea3c, 0x2ea4c, 0x2ea64, 0x2ea7c, 0x2eab8, 0x2eacc),
	4: (0x487ac, 0x487bc, 0x487cc, 0x487f4, 0x48804, 0x48814, 0x48824, 0x4883c, 0x48850),
	5: (0x4b8f0, 0x4b900, 0x4b910, 0x4b920, 0x4b930, 0x4b948),
	6: (0x26e3c, 0x26e4c, 0x26e5c, 0x26e6c, 0x26e78, 0x26e88),
	7: (0x4c3a0, 0x4c3ac, 0x4c3b8, 0x4c3e0, 0x4c3f4, 0x4c408, 0x4c41c, 0x4c430, 0x4c444, 0x4c45c, 0x4c46c),
	8: (0x52cf4, 0x52d00, 0x52d0c, 0x52d20, 0x52d34, 0x52d44),
	9: (0x51eac, 0x51eb8, 0x51ec4, 0x51ed4, 0x51ef4, 0x51f0c, 0x51f24, 0x51f44, 0x51f54, 0x51f64),
	10: (0x52528, 0x52534, 0x52540, 0x52558, 0x5256c, 0x5257c, 0x52590),
	12: (0x4948c, 0x4949c, 0x494ac, 0x494b8, 0x494cc, 0x494e0, 0x494f4, 0x49504),
	13: tuple(0x53048+16*i for i in range(5)),
	15: (0x534e0, 0x534f0, 0x53504, 0x53514, 0x53528),
	16: (0x53b58, 0x53b68, 0x53b84, 0x53b9c, 0x53bac, 0x53bbc, 0x53bcc, 0x53bdc,
		0x53bec, 0x53c04, 0x53c20, 0x53c34, 0x53c48, 0x53c5c, 0x53c70),
	17: (0x53e58,),
	18: (0x54100, 0x54110, 0x54128, 0x5413c, 0x54150, 0x54164, 0x5417c),
	22: (0x544ac, 0x544bc),
	23: (0x4a7cc,),
	24: (0x54978, *(0x549e8-16*i for i in range(7))),
	27: (0x4cc6c, 0x4cc80, 0x4cc94, 0x4cca4, 0x4ccb0, 0x4ccc0, *(0x4ccd0+20*i for i in range(5))),
	28: (0x4d4c0, 0x4d4cc, 0x4d4d8, 0x4d500, 0x4d510),
	29: (0x552cc, 0x552fc, 0x55328, 0x55350, 0x55364, *(0x55374+20*i for i in range(5))),
	30: (0x42b78,),
	31: (0x49ad8, 0x49ae8, 0x49af8, 0x49b04, 0x49b14, 0x49b2c, 0x49b40, 0x49b58, 0x49b68),
	32: (0x48eb8, 0x48ecc, 0x48edc),
	33: (0x562c4, 0x562d8, 0x562ec, 0x56300, 0x56314, 0x56324, 0x56334, 0x56348),
	34: (0x55b74, 0x55b80, 0x55b8c, 0x55b9c, 0x55bb8, 0x55bd0, 0x55be8),
}
INDICATORS = (0x552e4, 0x55310, 0x5533c, 0x553d8, 0x553f4, 0x55410)
HOME_IMAGES = (0x2588c, 0x258c0, 0x258e4, 0x25904)
ALT_IMAGES = (0x2588c, 0x258a8)

# These are argument types at the C call, independent of the displayed wording.
# i = promoted signed integer, u = unsigned word, d = double, s = string.
FORMATS = {
	0x254c8: ("i", "home fan refresh"), 0x2582c: ("i", "home fan"),
	0x25884: ("ii", "home temperatures"), 0x26714: ("uuu", "transfer statistics"),
	0x26748: ("iii", "filament temperatures"), 0x2d580: ("uu", "filament command 1"),
	0x2d594: ("uu", "filament command 2"), 0x2e86c: ("i", "print fan"),
	0x2e9e4: ("i", "print fan refresh"), 0x2ea94: ("iiiiiid", "elapsed time and Z"),
	0x2eab0: ("ii", "print temperatures"), 0x42b88: ("iii", "diagnostics"),
	0x487dc: ("d", "jog X"), 0x487e4: ("d", "jog Y"), 0x487ec: ("d", "jog Z"),
	0x48eec: ("iii", "preset tool"), 0x48ef8: ("ii", "preset bed"),
	0x4c47c: ("i", "extrusion temperature"), 0x4c484: ("ii", "extrusion units"),
	0x4c490: ("ii", "extrusion tens"), 0x4c49c: ("ii", "extrusion thousands"),
	0x4d4f4: ("iii", "filament tool"), 0x51e6c: ("i", "heater tool"),
	0x51e70: ("", "heater bed"), 0x51f3c: ("ii", "heater temperatures"),
	0x52550: ("u", "speed or flow"), 0x54474: ("s", "network field"),
	0x55c00: ("", "height caption"), 0x55c0c: ("d", "height value"), 0x5635c: ("d", "point value"),
}
for base, page in ((0x4b958, "running"), (0x26ea0, "paused")):
	for delta, args, label in ((0, "ii", "tool and bed"), (16, "i", "tool"), (24, "ii", "tool and fan"), (40, "i", "fan")):
		FORMATS[base+delta] = args, page+" "+label
for base in (0x528cc, 0x52cb0):
	for delta, args, label in ((0, "", "title"), (4, "i", "value"), (8, "", "off")):
		FORMATS[base+delta] = args, "fan "+label

# Smallest C destination per call family, including the terminating NUL.
# q5_format does not receive a buffer length.
FORMAT_SIZES = {
	0x254c8: 33, 0x2582c: 33, 0x26714: 200, 0x2d580: 52, 0x2d594: 52,
	0x42b88: 56, 0x487dc: 20, 0x487e4: 20, 0x487ec: 20,
	0x51e6c: 12, 0x51e70: 12, 0x52550: 12, 0x528cc: 12, 0x52cb0: 12,
	0x54474: 101, 0x55c00: 20, 0x55c0c: 20,
}
for base in (0x4b958, 0x26ea0):
	for delta in (0, 16, 24, 40):
		FORMAT_SIZES[base+delta] = 52

TEXT = {
	"dialog": (0x26110, 0x266b0, 0x266d0, 0x266f0, 0x26704),
	"caption seed": (0x26114, 0x26df4, 0x2e5f0, 0x48654, 0x48ea8, 0x4a514, 0x4b8a0,
		0x4c3c8, 0x4c3d4, 0x4d4e8, 0x51ee4, 0x524f4, 0x52ce8, 0x55aa4, 0x55bac, 0x56214),
	"activity": (0x2e0d0, 0x49cd0, 0x49cd8, 0x49ce4, 0x49cf0),
	"diagnostics": (0x42afc, 0x42b20, 0x42b28, 0x42b30, 0x42b44, 0x42b58, 0x42b68),
	"preset button": (0x48e70,),
	"calibration": (0x5995c, 0x59974, 0x59984, 0x59994, 0x599ac),
	"main loop status": tuple(0x71628+12*i for i in range(6)),
}
# Keep the two outputs of action 4012 in call order. 1109 reuses the Z label.
REPORTS = {
	0x72ccc: ("report_position", (1005,)), 0x72ce4: ("report_position", (1006,)),
	0x72cfc: ("report_position", (1007, 1109)), 0x72d68: ("report_position", (1008,)),
	0x72d14: ("report_position", (1018,)), 0x72d30: ("report_position", (1019,)),
	0x72d4c: ("report_position", (1020,)), 0x72ca8: ("report_position", (1021, 1022, 1023, 1024)),
	0x6b4e8: ("label_int_line", (1096,)), 0x72cbc: ("output", (1099,)),
	0x6ba40: ("report_suffix", (4012,)), 0x6b5b8: ("output", (4012,)),
}

# Symbols in slot order. The C dispatchers select local methods by identity.
TABLES = {
	0x395b8: ("utf8_decode", "utf8_size"),
	0x4b094: ("byte_decode", "byte_size"),
	0x7310c: ("file_line_width", "file_line_length", "file_line_draw"),
	0x73134: ("draw_rgb565",),
	0x59cd8: ("bitmap_draw", "bitmap_width", "bitmap_height"),
	0x72ec0: tuple("display_"+suffix for suffix in ("pack", "expand", "mask", "bitmap", "hline", "vline",
		"fill", "get", "bounds", "put", "invert", "noop")),
}
for offset, effect in ((0x71ed4, "bevel"), (0x72ba4, "border"), (0x72f48, "plain")):
	TABLES[offset] = tuple(effect+"_"+suffix for suffix in ("out", "in", "out_rect", "in_rect", "bounds"))
FONTS = {
	0x691b4: ("proportional", "menu and widgets"),
	0x6d53c: ("proportional", "empty root directory except languages 6 and 7"),
	0x6ed4c: ("proportional", "startup button and caption"),
	0x705d0: ("fixed", "desktop and progress"),
	0x70bfc: ("external", "file path and diagnostic text"),
}
# The external font shares the proportional methods. Its identity selects
# the byte table and the SPI glyph reader instead of inline character data.
FONT_CALLBACKS = {
	"proportional": (0x72258, 0x723c4, 0x72418, 0x7241e),
	"fixed": (0x7282c, 0x7295e, 0x72974, 0x7297a),
}

# Serial offsets are independent of application flash offsets.
SPI = {
	"records": [
		{"use": use, "start": start, "count": count, "step": 204, "bytes": 201}
		for use, start, count in (("menu 24 commands", 4, 7), ("menu 12 command", 0x854, 1),
			("menu 27 commands", 0x9ec, 5), ("dialog 17 command", 0xeb4, 1), ("menu 17 labels", 0x111a, 3))
	],
	"directory": {"count": 0x8000, "missing": 255, "names": 0x3000, "max_name_including_nul": 52,
		"lengths": 0x7000, "length_bytes": 4, "transfer_bits": 16, "pixels": 0x2f000, "step": 16384},
	"splash": {"start": 0x9000, "width": 320, "height": 240, "rows_per_read": 24, "pixel": "RGB565"},
	"glyphs": {"start": 0x62d000, "bytes": 32, "leads": [0x81, 0xfe], "trails": [0x40, 0xfe],
		"index": "190*(lead-129)+trail-(64 if trail<127 else 65)"},
}


def check(condition, *details):
	if not condition:
		raise AssertionError(*details)


def sources():
	for root in Path(__file__).resolve().parents:
		folder = root/"src"/"f103"
		if (folder/"display_catalog.c").is_file():
			return folder
	raise FileNotFoundError("Cannot locate the F103 sources")


def catalog(source):
	"""Expand the editable C initializer. Short rows retain the previous slot."""
	common = re.findall(r"\{(0x\w+),\s*(0x\w+)\}", source.split("#define LOCAL")[0])
	rows = {int(slot, 16): [int(key, 16)]*len(LANGUAGES) for slot, key in common}
	check(len(rows) == 50, "Shared label count")
	for slot, fields in re.findall(r"\{(0x\w+),\s*\{([^}]+)\}\}", source):
		keys = []
		for value in fields.split(","):
			field = value.strip()
			local = field.startswith("LOCAL(")
			key = int(field[6:-1] if local else field, 0)
			keys.append((0x40000 if local else 0x69000)+4*key if key else None)
		index = int(slot, 16)
		check(index not in rows and len(keys) <= len(LANGUAGES), slot)
		rows[index] = keys+[None]*(len(LANGUAGES)-len(keys))
	check(len(rows) == 211 and FORMAT_SLOTS.keys() <= rows.keys(), "Catalog slots")
	return dict(sorted(rows.items()))


def generators():
	at = 0x71158
	for size in (7, 10, 13, 15, 16, 17, *range(18, 69, 2)):
		yield at, size
		at += (size+3) & ~3


def callbacks(header):
	bindings = {int(k, 16): value for k, value in re.findall(r"case Q5_CALLBACK\((0x\w+)\): q5_(\w+)\(", header)}
	check(len(bindings) == 33, "Window callbacks", len(bindings))
	bindings.update({0x71eec: "pointer_dispatch", 0x5f0b0: "window_invalidate_child",
		0x59c90: "bitmap_draw", 0x5e69c: "display_put", 0x72664: "draw_rgb565"})
	for family, methods in FONT_CALLBACKS.items():
		for address, suffix in zip(methods, ("glyph", "width", "info", "has"), strict=True):
			bindings[address] = family+"_"+suffix
	return bindings


def inventory(folder=None):
	"""Return a JSON-compatible module interface. All key addresses are file offsets."""
	folder = folder or sources()
	rows = catalog((folder/"display_catalog.c").read_text(encoding="utf-8"))
	data = {}

	def add(offset, kind, **metadata):
		check(offset not in data, "Conflicting resources", hex(offset), data.get(offset), kind)
		data[offset] = dict(kind=kind, **metadata)

	for offset in sorted({value for keys in rows.values() for value in keys if value}):
		slots = [slot for slot in FORMAT_SLOTS if offset in rows[slot]]
		add(offset, "label", format_pages=[FORMAT_SLOTS[k] for k in slots])
	for page, names in ICONS.items():
		for offset in names:
			add(offset, "image_name", page=page, dimensions=[BUTTON])
	for offset in INDICATORS:
		add(offset, "image_name", page=29, dimensions=[INDICATOR])
	for offset in HOME_IMAGES:
		add(offset, "image_name", page=1, dimensions=[SMALL])
	for offset in ALT_IMAGES:
		if offset not in data:
			add(offset, "image_name", page=None, dimensions=[])
		data[offset]["dimensions"].append(BUTTON)
		data[offset]["alternate"] = "fan animation outside page 1"
	for name, tokens in TEXT.items():
		for offset in tokens:
			add(offset, "text", use=name)
	for offset, (args, use) in FORMATS.items():
		kind = "command_format" if offset in (0x2d580, 0x2d594) else "format"
		add(offset, kind, arguments=args, use=use, destination_bytes=FORMAT_SIZES.get(offset, 32))
	for offset, (receiver, actions) in REPORTS.items():
		# The position label is an error argument. Valid coordinates never print it.
		add(offset, "report_text", callee="q5_"+receiver, actions=actions,
			read_when="nonfinite XYZ" if receiver == "report_position" else "always",
			panel_actions=[a for a in actions if 1005 <= a <= 1008 or 1021 <= a <= 1024])
	for offset, (family, role) in FONTS.items():
		methods = FONT_CALLBACKS["proportional" if family == "external" else family]
		add(offset, "font", family=family, use=role, methods=methods, lines=0x7310c if family == "external" else None)
	add(0x66094, "glyph_pointers", stride=8, first=32, last=127, address="base + 8*code", bytes_per_glyph=16)
	for offset, size in generators():
		add(offset, "qr_generator", size=size)
	for offset, names in TABLES.items():
		add(offset, "method_table", symbols=["q5_"+s for s in names])
	for offset, name in callbacks((folder/"display_callbacks.h").read_text(encoding="utf-8")).items():
		add(offset, "callback", symbol="q5_"+name, thumb=True)
	for offset in (0x58c34, 0x58c38, 0x58c3c, 0x58c44):
		add(offset, "locale_id", use="decimal point" if offset == 0x58c38 else "retained slot")
	for offset in (0x6d55c, 0x6d578):
		add(offset, "startup_text", use="initial_panel pointer, no direct display reader identified")
	return {"flash": dict(sorted(data.items())), "languages": LANGUAGES, "catalog_byte_offsets": rows,
		"catalog_format_bytes": {0x1c: 80, 0x20: 80, 0x1c8: 32, 0x1cc: 32},
		"argument_types": {"i": "int", "u": "unsigned", "d": "double", "s": "string"},
		"identity_only": ["callback", "method_table", "locale_id"], "spi": SPI}

def validate_sources(folder, index):
	"""Check for new literal offsets. Indexed families are expanded in the manifest."""
	related = ("initial_state.h", "sd_browser_page.h", "sd_browser_page.c", "sd_main_loop.c",
		"numeric_locale.h", "numeric_locale.c")
	files = sorted(p for p in folder.iterdir() if p.suffix in (".c", ".h")
		and (p.name.startswith(("display_", "lcd_")) or p.name in related))
	check(set(related) <= {p.name for p in files}, "Missing related files")
	refs = {}
	for path in files:
		if path.name == "display_catalog.c":
			continue
		for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
			for token in re.findall(r"0x(?:0?80[\da-f]{5}|[1-7][\da-f]{4})(?![\da-f])", line.partition("//")[0], re.I):
				offset = int(token, 16)
				if offset >= 0x08007000:
					offset = (offset-0x08007000) & ~1
				if path.name == "display_assets.c" and offset == SPI["directory"]["pixels"]:
					continue
				if not offset:  # Q5_RESOURCE base
					continue
				check(offset in index["flash"], path.name, number, "Unclassified offset", hex(offset))
				refs.setdefault(offset, []).append((path.name, number))
	return refs


def summary(index):
	return dict(Counter(record["kind"] for record in index["flash"].values()))


def exercise(pair):
	from display_leveling import UI
	from display_panel_linked import startup
	from display_qr_grid_test import GRID
	from display_titles_test import CATALOG
	from machine import FLASH, require

	index = inventory()
	refs = validate_sources(sources(), index)
	stock = getattr(pair, "original", None)
	startup(pair)
	m = pair.rewrite
	for offset, obj in index["flash"].items():
		kind = obj["kind"]
		if kind == "callback":
			symbol = obj["symbol"]
			require(symbol in pair.entries)
			if stock:
				require(pair.offsets[symbol] == offset, symbol)
		elif kind == "qr_generator":
			require(m.read(GRID+0x1bc+4*obj["size"]) == FLASH+offset)
		elif kind == "method_table":
			for i, symbol in enumerate(obj["symbols"]):
				require(symbol in pair.entries, symbol)
				if stock:
					require(stock.read(FLASH+offset+4*i) == FLASH+pair.offsets[symbol]+1, hex(offset), symbol)
		elif kind == "font" and stock:
			# Check the descriptor ABI by reading method identifiers only.
			for i, target in enumerate((*obj["methods"], obj["lines"])):
				require(stock.read(FLASH+offset+4*i) == (FLASH+target+(i != 4) if target else 0), hex(offset), i)
		if kind in ("font", "startup_text", "method_table", "glyph_pointers", "locale_id"):
			require(offset in refs, "No reference", hex(offset))

	pair.call("locale_init")
	for field, offset in ((0, 0x58c34), (9, 0x58c38), (14, 0x58c3c), (15, 0x58c44)):
		require(m.read(0x200025e0+4*field) == FLASH+offset)

	# Start each pass with a marker in every slot. A missing translation
	# preserves the prior value. A shared label must survive every language.
	for column, language in enumerate(LANGUAGES):
		pair.write(CATALOG, b"\xa5"*1000)
		pair.write(UI+0x84, language, 1)
		pair.call("language_labels")
		for slot in range(0, 1000, 4):
			row = index["catalog_byte_offsets"].get(slot)
			key = row[column] if row else None
			require(m.read(CATALOG+slot) == (FLASH+key if key else 0xa5a5a5a5), language, hex(slot))


def self_test(sections, entries):
	from display_panel_linked import Standalone

	pair = Standalone(sections, entries)
	exercise(pair)
	return pair.count


def verify(pair):
	pair.reset()
	exercise(pair)


if __name__ == "__main__":
	result = inventory()
	refs = validate_sources(sources(), result)
	if sys.argv[1:] == ["--summary"]:
		print(len(refs), "literal offsets,", len(result["flash"]), "identifiers")
		print(summary(result))
	elif len(sys.argv) == 1:
		print(json.dumps(result, indent="\t"))
	else:
		raise SystemExit("Expected no arguments for JSON, or --summary")
