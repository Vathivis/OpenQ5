"""Provide synthetic resources to a single Cortex-M3 machine without a firmware archive."""
from contextlib import contextmanager, ExitStack
from struct import pack, unpack

import unicorn as uc

from display_bus import lcd, DATA, PANEL
from display_letters import X
from display_leveling import MENU, UI
from display_panel_linked import Standalone, invoke, startup
from display_qr_grid_test import GRID, WORDS, SIZE, COUNT
from display_qr_test import check_parity, double, multiply
from display_samples import SR, DR
from display_shapes import DRAW, CLIP
from display_titles_test import CATALOG
from machine import FLASH, SRAM, require

LANGUAGES = (1, 2, 3, 6, 7, 10, 12)
FIXED = (FLASH+0x691b4, FLASH+0x705d0, FLASH+0x6ed4c)
EXTERNAL = FLASH+0x70bfc
# Test-only read-only storage. Keep it separate from application resources,
# the test executable, service stubs, peripheral registers and all SRAM.
ROM = 0x08200000
LABEL_BYTES = 1000


def selector(machine, entries):
	"""Resolve the seven catalogs and generator slots from the linked C alone."""
	regs = machine.cpu.context_save()
	ram = bytes(machine.cpu.mem_read(SRAM, 65536))
	events, inputs = machine.events, machine.inputs
	machine.events, machine.inputs = [], {}
	try:
		invoke(machine, entries["q5_load_runtime"], (0,))
		rows = {length: machine.read(GRID+0x1bc+4*length) for length in range(7, 69)}
		labels = {}
		for language in LANGUAGES:
			machine.write(CATALOG, bytes(LABEL_BYTES))
			machine.write(UI+0x84, language, 1)
			invoke(machine, entries["q5_language_labels"])
			values = unpack("<250I", machine.cpu.mem_read(CATALOG, LABEL_BYTES))
			labels[language] = {i: value for i, value in enumerate(values) if value}
		return labels, {length: address for length, address in rows.items() if address}
	finally:
		machine.write(SRAM, ram)
		machine.cpu.context_restore(regs)
		machine.events, machine.inputs = events, inputs


def parity_tables(rows):
	# Derive coefficients independently of the original flash contents.
	powers = {}
	value = 1
	for power in range(255):
		powers[value] = power
		value = double(value)
	poly = [1]
	data = {}
	for n in range(1, max(rows)+1):
		poly.append(0)
		for i in range(n, 0, -1):
			poly[i] ^= multiply(value, poly[i-1])
		value = double(value)
		if n in rows:
			data[rows[n]] = bytes(powers[x] for x in poly[1:])
	return data


def font_tables():
	# Font methods remain the stock callback IDs. The C dispatcher binds
	# them to the compiled drawing routines. The patterns have no font input.
	data = {}
	glyphs = ROM+0x100
	data[ROM] = pack("<IIIHHBBB", glyphs, 0, 0, 32, 126, 4, 5, 1)
	data[glyphs] = bytes((i*73+19) & 0xf0 for i in range(95*5))
	for address in FIXED:
		data[address] = pack("<5I4BI", FLASH+0x7282d, FLASH+0x7295f, 0, 0, 0, 5, 5, 1, 1, ROM)
	ranges, chars = ROM+0x40, ROM+0x60
	data[ranges] = pack("<HHIIHHII", 32, 127, chars, ranges+12, 0x8140, 0xfefe, chars+8, 0)
	data[chars] = pack("<BBBxIBBBxI", 8, 8, 1, 0, 16, 16, 2, 0)
	data[EXTERNAL] = pack("<5I4BI", FLASH+0x72259, FLASH+0x723c5, 0, 0, FLASH+0x7310c, 16, 16, 1, 1, ranges)
	for code in range(32, 128):
		address = ROM+0x400+(code-32)*16
		data[FLASH+0x66094+8*code] = pack("<I", address)
		data[address] = bytes((41*code+23*i) & 255 for i in range(16))
	return data


class PanelResources:
	"""Build once from the C machine, then attach to either test machine."""
	def __init__(self, machine, entries):
		self.catalog, self.generators = selector(machine, entries)
		tokens = sorted(set().union(*(row.values() for row in self.catalog.values())))
		require(len(tokens) <= 26*26)
		self.labels = {token: bytes((76, 65+i//26, 65+i%26, 0)) for i, token in enumerate(tokens)}
		self.data = {**self.labels, **font_tables(), **parity_tables(self.generators)}

	@contextmanager
	def attach(self, machine, *, original=False, extra=None):
		"""Install resources for this machine and undo the mappings on exit."""
		objects = {**self.data, **(extra or {})}
		pages = set()
		with ExitStack() as cleanup:
			cpu = machine.cpu
			previous = 0
			for address, payload in sorted(objects.items()):
				end = address+len(payload)
				require(previous <= address < end, "Overlapping panel objects", hex(address))
				previous = end
				require(FLASH+0x8000 <= address < end <= FLASH+0x74000 or ROM <= address < end <= ROM+4096)
				if original and address < ROM:
					cleanup.callback(machine.write, address, bytes(cpu.mem_read(address, len(payload))))
				else:
					for base in range(address & ~4095, end, 4096):
						if base not in pages:
							cpu.mem_map(base, 4096, uc.UC_PROT_READ)
							cleanup.callback(cpu.mem_unmap, base, 4096)
							pages.add(base)
				machine.write(address, payload)
			yield


def catalog_test(pair, resources):
	m = pair.machines[0]
	pair.write(PANEL, 0x9341, 2)
	pair.write(DRAW+16, CLIP)
	pair.write(DRAW, pack("<HH", 0x0000, 0xffff))
	pair.write(DRAW+42, 2, 2)
	pair.call("desktop_init")
	pair.call("menu_defaults")
	pair.call("text_encoding_default")
	require(len(resources.labels) == 596)
	require(len(set().union(*(row.keys() for row in resources.catalog.values()))) == 211)
	seen = set()
	for language, slots in resources.catalog.items():
		require(len(slots) == (211 if language in (1, 2, 3) else 202))
		pair.write(CATALOG, bytes(LABEL_BYTES))
		pair.write(UI+0x84, language, 1)
		pair.call("language_labels")
		for index, token in enumerate(unpack("<250I", m.cpu.mem_read(CATALOG, LABEL_BYTES))):
			require(token == slots.get(index, 0))
			if not token or token in seen:
				continue
			require(m.string(token) == resources.labels[token][:-1])
			require(pair.call("gui_text_width", token, results=1) == 15)
			seen.add(token)
		pair.write(MENU, bytes((1, 31, 29, 33)))
		pair.write(MENU+0x32, 3, 1)
		parts = []
		for i, slot in enumerate((0xab24, 0xab48, 0xac1c, 0xacf0)):
			p = pair.call("menu_segment", i, results=1)
			parts.append(resources.labels[m.read(SRAM+slot)][:-1])
			require(m.string(p) == parts[-1])
		title = pair.call("menu_title", results=1)
		require(m.string(title) == b">".join(parts))
		pair.call("draw_text_at", title, 8, 3, limit=1200000)
		require(m.read(X, 2) == 8+15*5)
		require(any(e[:2] == ("write", DATA) for e in m.events))
	require(seen == resources.labels.keys())


def fonts(pair):
	text = SRAM+0xe100
	m = pair.machines[0]
	pair.write(text, b"QR5\0")
	for font in FIXED:
		pair.call("font_select", font, results=1)
		pair.call("draw_text_at", text, 12, 9)
		require(m.read(X, 2) == 27 and any(e[:2] == ("write", DATA) for e in m.events))
	pair.call("font_select", EXTERNAL, results=1)
	pair.call("text_encoding_file")
	for code in range(32, 128):
		pair.write(text, bytes((code, 0)))
		require(pair.call("gui_text_width", text, results=1) == 8)
		pair.call("draw_text_at", text, 1, 3, limit=400000)
		require(m.read(X, 2) == 9 and any(e[:2] == ("write", DATA) for e in m.events))
	for code in (0x8140, 0x817e, 0x8180, 0x8240, 0xfefe):
		pair.write(text, b"A"+code.to_bytes(2, "big")+b"\0")
		require(pair.call("gui_text_width", text, results=1) == 24)
		glyph = bytes((code+29*i) & 255 for i in range(32))
		pair.feed(SR, [2, 1]*36)
		pair.feed(DR, bytes(4)+glyph)
		pair.call("draw_text_at", text, 10, 4, limit=700000)
		require(m.read(X, 2) == 34 and m.cpu.mem_read(0x2000cd30, 32) == glyph)
		lead, trail = divmod(code, 256)
		address = 0x62d000+32*((lead-0x81)*190+trail-0x40-(trail >= 0x80))
		writes = bytes(e[3] for e in m.events if e[:2] == ("write", DR))
		require(writes == b"\x03"+address.to_bytes(3, "big")+b"\xa5"*32)


def symbols(pair, resources):
	m = pair.machines[0]
	require(len(resources.generators) == 32)
	for length, address in resources.generators.items():
		require(m.read(GRID+0x1bc+4*length) == address)
		require(len(resources.data[address]) == length)
	# Exercise the stock startup pointers and the unmodified C error-word path.
	for length, size, parity in ((1, 21, 7), (17, 21, 7), (18, 25, 10), (33, 29, 15), (54, 33, 20)):
		startup(pair)
		text = SRAM+0x87f8 if length <= 23 else SRAM+0xe100
		pair.write(text, b"k"*length+b"\0")
		require(pair.call("qr_encode", text, results=1, limit=5000000) == 1)
		require(m.read(SIZE) == size)
		check_parity(m.cpu.mem_read(WORDS, m.read(COUNT)), parity)


def check_cleanup(pair, resources):
	# Deliberately interrupt a test after replacing a label. Both the
	# original bytes and the list of mapped pages must survive the exit.
	class Interrupted(Exception):
		pass

	token = next(iter(resources.labels))
	for machine in pair.machines:
		regions = list(machine.cpu.mem_regions())
		old = machine is not pair.rewrite
		if old:
			before = {a: bytes(machine.cpu.mem_read(a, len(v))) for a, v in resources.data.items() if a < ROM}
		try:
			with resources.attach(machine, original=old, extra={token: b"Q5\0"}):
				require(machine.string(token) == b"Q5")
				require(any(start <= ROM <= end and flags == uc.UC_PROT_READ
					for start, end, flags in machine.cpu.mem_regions()))
				raise Interrupted()
		except Interrupted:
			pass
		require(list(machine.cpu.mem_regions()) == regions)
		if old:
			require(all(machine.cpu.mem_read(a, len(v)) == v for a, v in before.items()))


def exercise(pair):
	startup(pair)
	m = pair.rewrite
	before = bytes(m.cpu.mem_read(SRAM, 65536))
	resources = PanelResources(m, pair.entries)
	require(m.cpu.mem_read(SRAM, 65536) == before)
	check_cleanup(pair, resources)
	regions = [list(machine.cpu.mem_regions()) for machine in pair.machines]
	with ExitStack() as cleanup:
		for machine in pair.machines:
			cleanup.enter_context(resources.attach(machine, original=machine is not m))
		with lcd(pair):
			catalog_test(pair, resources)
			fonts(pair)
		symbols(pair, resources)
	for machine, expected in zip(pair.machines, regions):
		require(list(machine.cpu.mem_regions()) == expected)


def verify(pair):
	pair.reset()
	exercise(pair)


def self_test(sections, entries):
	panel = Standalone(sections, entries)
	exercise(panel)
	return panel.count
