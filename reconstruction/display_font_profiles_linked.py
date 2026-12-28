"""Verify the display resource ABI with generated glyphs for all five font identities."""
from contextlib import contextmanager, ExitStack
from struct import pack

import unicorn as uc

from display_bus import lcd, DATA, PANEL
from display_letters import ORIGIN, X, Y
from display_leveling import UI
from display_panel_linked import Standalone, startup
from display_resource_index_linked import FONTS, LANGUAGES, inventory
from display_resources_linked import PanelResources, ROM
from display_samples import DR, SR
from display_shapes import CLIP, DRAW
from display_titles_test import CATALOG
from machine import FLASH, SRAM, require


TABLE_BASE = ROM+0x2000
FIXED, EXTERNAL = 0x705d0, 0x70bfc
MENU, DIRECTORY, STARTUP = 0x691b4, 0x6d53c, 0x6ed4c
# The synthetic menu and directory fonts cover the basic multilingual plane
# with repeated patterns. A high byte changes the range, not the glyph art.
PAGES = [(i*256, i*256+255) for i in range(1, 256) if not 0xd8 <= i <= 0xdf]
RANGES = {
	MENU: [(32, 127), (160, 255), *PAGES],
	DIRECTORY: [(32, 126), (160, 255), *PAGES],
	STARTUP: [(160, 255), (32, 126)],
	FIXED: [(32, 126), (144, 255)],
	EXTERNAL: [(32, 127)]+[(lead*256+64, lead*256+254) for lead in range(254, 128, -1)],
}


def width(code):
	return 3+code%4


class ProfileTables(PanelResources):
	"""Use the existing synthetic catalog and parity tables with distinct font methods."""
	def __init__(self, machine, entries):
		super().__init__(machine, entries)
		self.index = inventory()
		self.tables = bytearray()
		# Retain the generated ASCII pixels, replacing only the old font maps.
		self.data = {p: v for p, v in self.data.items() if not ROM <= p < ROM+0x400}

		def put(record):
			while len(self.tables) % 4:
				self.tables.append(0)
			address = TABLE_BASE+len(self.tables)
			self.tables.extend(record)
			return address

		# Each row starts with one lit pixel. The remaining bits distinguish
		# the synthetic rows even when a glyph is partially clipped.
		bits = put(bytes(0x80 | ((23*i+71*y) & 127) for i in range(256) for y in range(7)))
		chars = put(b"".join(pack("<BBBxI", width(i), width(i), 1, bits+7*i) for i in range(256)))
		pairs = put(b"".join(pack("<hh", i, 128 if i%3 == 0 else -1) for i in range(112)))
		extension = put(pack("<HHI", 144, 255, pairs))
		fixed_map = put(pack("<IIIHHBBB", bits+32*7, bits, extension, 32, 126, 5, 6, 1))
		single = put(pack("<BBBxI", 8, 8, 1, 0))
		double = put(pack("<BBBxI", 16, 16, 2, 0))
		for key in FONTS:
			obj = self.index["flash"][key]
			head = fixed_map
			if key != FIXED:
				head = 0
				for first, last in reversed(RANGES[key]):
					record = chars+8*(first & 255)
					if key == EXTERNAL:
						record = single if first == 32 else double
					head = put(pack("<HHII", first, last, record, head))
			callbacks = [FLASH+offset+1 for offset in obj["methods"]]
			ops = FLASH+obj["lines"] if obj["lines"] else 0
			height = 16 if key == EXTERNAL else 7
			self.data[FLASH+key] = pack("<5I4BI", *callbacks, ops, height, height, 1, 1, head)

	@contextmanager
	def attach(self, machine, *, original=False, extra=None):
		with super().attach(machine, original=original, extra=extra):
			span = (len(self.tables)+4095) & ~4095
			machine.cpu.mem_map(TABLE_BASE, span, uc.UC_PROT_READ)
			try:
				machine.write(TABLE_BASE, bytes(self.tables))
				yield
			finally:
				machine.cpu.mem_unmap(TABLE_BASE, span)


def ranges(m, key):
	"""Read interval metadata only. No font contents are inputs to the fixture."""
	node = m.read(FLASH+key+24)
	if key == FIXED:
		extension = m.read(node+8)
		return [(m.read(ptr, 2), m.read(ptr+2, 2)) for ptr in (node+12, extension)]
	result = []
	visited = set()
	while node:
		require(node not in visited, "Font interval cycle", hex(key))
		visited.add(node)
		start = m.read(node, 2)
		end = m.read(node+2, 2)
		require(start <= end)
		result.append((start, end))
		node = m.read(node+8)
	return result


def codepoints(intervals):
	return {i for first, last in intervals for i in range(first, last+1)}


def stock_metadata(m, tables):
	# A coverage check only. The generated fonts can also represent codes
	# absent from the sparse menu and empty-directory fonts.
	for key, count in ((MENU, 1128), (DIRECTORY, 62), (STARTUP, 191), (FIXED, 207), (EXTERNAL, 24162)):
		supplied = codepoints(RANGES[key])
		original = codepoints(ranges(m, key))
		require(len(original) == count and original <= supplied, hex(key), len(original-supplied))
		if key not in (MENU, DIRECTORY):
			require(supplied == original)
	for n, address in tables.generators.items():
		require(m.cpu.mem_read(address, n) == tables.data[address], "QR coefficient mismatch", n)


def audit(m, index, expected=RANGES):
	"""Check mapped resources. A provider can supply its own interval lists."""
	for key, record in index["flash"].items():
		address = FLASH+key
		if record["kind"] == "font":
			for i, method in enumerate(record["methods"]):
				require(m.read(address+4*i) == FLASH+method+1, hex(key), i)
			require(m.read(address+16) == (FLASH+record["lines"] if record["lines"] else 0))
			require(m.read(address+20, 1) and m.read(address+21, 1))
			require(codepoints(ranges(m, key)) == codepoints(expected[key]), hex(key))
		elif record["kind"] == "glyph_pointers":
			for code in range(record["first"], record["last"]+1):
				ptr = m.read(address+code*record["stride"])
				require(ptr and len(m.cpu.mem_read(ptr, record["bytes_per_glyph"])) == 16)
		elif record["kind"] == "label":
			require(m.string(address), "Empty test label", hex(key))
			if record["format_pages"]:
				require(b"%" not in m.string(address).replace(b"%%", b""))
		elif record["kind"] == "qr_generator":
			# A generator of degree n has each of the first n powers of
			# two as roots. Evaluate it without reusing the table builder.
			assert_roots(m.cpu.mem_read(address, record["size"]))


def assert_roots(exponents):
	def times_two(n):
		return (n << 1) ^ (0x11d if n & 128 else 0)

	values = [1]
	for _ in range(254):
		values.append(times_two(values[-1]))
	coefficients = [values[e] for e in exponents]
	for i in range(len(coefficients)):
		value = 1
		for c in coefficients:
			for _ in range(i):
				value = times_two(value)
			value ^= c
		require(value == 0, "Invalid QR root", len(coefficients), i)

def label_slots(pair, index):
	m = pair.rewrite
	rows = index["catalog_byte_offsets"]
	require(set(index["languages"]) == set(LANGUAGES))
	previous = {}
	pair.write(CATALOG, bytes(1000))
	for lang in (3, 10, 2, 6, 12, 1, 7):
		pair.write(UI+0x84, lang, 1)
		pair.call("language_labels")
		for slot, fields in rows.items():
			offset = fields[LANGUAGES.index(lang)]
			if offset:
				previous[slot] = FLASH+offset
			require(m.read(CATALOG+slot) == previous[slot])


def character(pair, key, code, present):
	m = pair.rewrite
	family = "fixed" if key == FIXED else "proportional"
	require(pair.call(family+"_has", FLASH+key, code, results=1) == present, hex(key), hex(code))
	advance = 6 if key == FIXED else 0
	if present and key != FIXED:
		advance = (16 if code > 127 else 8) if key == EXTERNAL else width(code & 255)
	require(pair.call("character_width", code, results=1) == advance, hex(key), hex(code))
	pair.write(X, pack("<2H", 12, 8))
	glyph = None
	if key == EXTERNAL and code > 127 and present:
		glyph = bytes((9*code+23*i) & 255 for i in range(32))
		pair.feed(SR, [2, 1]*36)
		pair.feed(DR, bytes(4)+glyph)
	pair.call("text_character", code, limit=500000)
	if code == 10:
		x, y = 3, 8+(16 if key == EXTERNAL else 7)
	else:
		x, y = 12+(0 if code == 13 else advance), 8
	require((m.read(X, 2), m.read(Y, 2)) == (x, y), hex(key), hex(code), x, y)
	require(any(e[:2] == ("write", DATA) for e in m.events) == present, hex(key), hex(code))
	if glyph:
		lead, trail = divmod(code, 256)
		address = 0x62d000+32*(190*(lead-129)+trail-64-(trail >= 127))
		request = bytes(e[3] for e in m.events if e[:2] == ("write", DR))
		require(request == b"\x03"+address.to_bytes(3, "big")+b"\xa5"*32)
		require(m.cpu.mem_read(0x2000cd30, 32) == glyph)


def draw(pair):
	pair.write(PANEL, 0x9341, 2)
	pair.write(DRAW+16, CLIP)
	pair.write(DRAW, pack("<HH", 0, 0xffff))
	pair.write(DRAW+42, 2, 2)
	pair.write(ORIGIN, 3, 2)
	pair.call("desktop_init")
	pair.call("text_encoding_default")
	for key in FONTS:
		pair.call("font_select", FLASH+key, results=1)
		charset = codepoints(RANGES[key])
		for code in (*range(32), 32, 65, 87, 126, 127, 128, 143, 144, 159, 160, 255, 256):
			character(pair, key, code, code in charset)
		if key == EXTERNAL:
			for code in (0x8140, 0x817e, 0x817f, 0x8180, 0x81fe, 0x81ff, 0x8200, 0xfe40, 0xfefe, 0xff40):
				character(pair, key, code, code in charset)
		elif key in (MENU, DIRECTORY):
			for code in (0x3b1, 0x416, 0x4e00, 0x9ede, 0xd800):
				character(pair, key, code, code in charset)


def exercise(pair):
	startup(pair)
	tables = ProfileTables(pair.rewrite, pair.entries)
	if hasattr(pair, "original"):
		stock_metadata(pair.original, tables)
	with ExitStack() as stack:
		for m in pair.machines:
			stack.enter_context(tables.attach(m, original=m is not pair.rewrite))
			audit(m, tables.index)
		label_slots(pair, tables.index)
		with lcd(pair):
			draw(pair)


def self_test(sections, entries):
	pair = Standalone(sections, entries)
	exercise(pair)
	return pair.count


def verify(pair):
	pair.reset()
	exercise(pair)
