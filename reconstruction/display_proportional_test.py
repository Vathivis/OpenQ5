"""Check variable fonts, synthetic glyph reads and the external font's R7 path."""
from contextlib import contextmanager
from itertools import product
from random import Random
from struct import pack
from unittest.mock import patch

import unicorn as uc

from display_bus import lcd, PANEL
from display_images import callbacks, TARGET, DRIVER, stack
from display_letters import FONT, X
from display_shapes import DRAW, MODE, CLIP
from machine import FLASH, require

RANGES, CHARS, PAINT = 0x20003100, 0x20003200, 0x20004000
EXTERNAL, GLYPH, INVALID = 0x08077bfc, 0x2000cd30, 0x20005000


@contextmanager
def assets(pair, data):
	"""Give both machines identical synthetic objects at the requested data addresses."""
	saved = {}
	pages = set()
	try:
		for address, payload in data.items():
			require(FLASH+0x8000 <= address and address+len(payload) <= FLASH+0x74000)
			saved[address] = bytes(pair.original.cpu.mem_read(address, len(payload)))
			for page in range(address & ~4095, address+len(payload), 4096):
				if page not in pages:
					pair.rewrite.cpu.mem_map(page, 4096, uc.UC_PROT_READ)
					pages.add(page)
			pair.write(address, payload)
		yield
	finally:
		for address, payload in reversed(saved.items()):
			pair.original.write(address, payload)
		for page in pages:
			pair.rewrite.cpu.mem_unmap(page, 4096)


def support(pair):
	rng = Random(0x7243a)
	pair.reset()
	for i in range(120):
		pair.write(DRAW, rng.randbytes(4))
		for name in ("gui_background", "gui_foreground", "gui_background_pixel", "gui_foreground_pixel"):
			pair.call(name, results=1)
		pair.write(PAINT, rng.randbytes(132))
		dest = PAINT+(i % 4)
		require(pair.call("gui_memset", dest, rng.getrandbits(32), i, results=1) == dest)


def ordinary(pair):
	pair.reset()
	pair.write(PANEL, 0x9341, 2)
	pair.write(PAINT, Random(0x72258).randbytes(256))
	pair.write(DRAW+24, FONT)
	pair.write(DRAW, pack("<2H", 0x1234, 0x8592))
	pair.write(CLIP, pack("<4h", 0, 0, 12, 8))
	pair.write(RANGES, pack("<HHIIHHII", 33, 35, CHARS, RANGES+12, 0x300, 0x301, CHARS+24, 0))
	for i in range(5):
		pair.write(CHARS+8*i, pack("<BBBxI", 3+i, 4+i, 1, PAINT+16*i))
	pair.write(FONT+20, pack("<BBbbI", 3, 5, 1, 1, RANGES))
	pair.call("proportional_info", FONT, INVALID)
	require(pair.original.read(INVALID, 2) == 1)
	with lcd(pair):
		for code, scale, mode, x in product((0, 33, 34, 35, 36, 0x300, 0x301, 0x302, 0xffff, 0x10000),
				(1, 2), (0, 2, 4, 6), (-2, 4)):
			pair.write(FONT+22, pack("<bb", scale, scale))
			pair.write(X, pack("<hh", x, 1))
			pair.write(DRAW+42, mode, 2)
			pair.write(MODE, mode ^ 4, 1)
			present = pair.call("proportional_has", FONT, code, results=1)
			width = pair.call("proportional_width", code, results=1)
			pair.call("proportional_glyph", code, INVALID)
			require(pair.original.read(X, 2) == (x+width+scale*present) & 0xffff)
			if not present:
				require(not pair.original.events)


def external_data():
	return {EXTERNAL: bytes(20)+pack("<BBbbI", 16, 16, 1, 1, RANGES),
		0x0806d094+8*0x41: pack("<I", PAINT), 0x0806d094+8*0x7f: pack("<I", PAINT+32)}


def invoke(pair, code):
	run = pair.original.run

	def seed(entry, argv, registers, *args):
		registers = list(registers)
		registers[7] = INVALID
		return run(entry, argv[:1], registers, *args)

	with patch.object(pair.original, "run", seed):
		pair.call("proportional_glyph", code, INVALID)


def external(pair):
	def spi(m, dest, address, count, _):
		m.events.append(("read", dest, address, count, m.read(dest, count)))
		m.write(dest, bytes(range(count)))

	def draw(m, *args):
		m.events.append(("bitmap", *args, *stack(m, 6)))

	pair.reset()
	pair.write(DRAW+24, EXTERNAL)
	pair.write(DRAW+42, 2, 2)
	pair.write(DRAW, pack("<HH", 0xbeef, 0xcafe))
	pair.write(RANGES, pack("<HHIIHHII", 0x20, 0x7f, CHARS, RANGES+12, 0x80, 0xffff, CHARS+8, 0))
	pair.write(CHARS, pack("<BBBxIBBBxI", 8, 8, 1, 0, 16, 16, 2, 0))
	with assets(pair, external_data()), callbacks(pair, dict(draw=draw)) as cb:
		pair.write(TARGET, DRIVER)
		pair.write(DRIVER, cb["draw"])
		with pair.intercept("spi_read"):
			pair.mock("spi_read", spi)
			for code in (0x1f, 0x41, 0x7f, 0x80, 0x81, 0x8040, 0x813f, 0x8140, 0x817e, 0x817f,
					0x8180, 0x81fe, 0x81ff, 0x8240, 0xfefe, 0xff81, 0xffff, 0x10000):
				pair.write(GLYPH, bytes([0xcd])*32)
				pair.write(INVALID, bytes([0xa5])*32)
				pair.write(X, pack("<hh", -1, 7))
				pair.write(DRAW+28, 0)
				width = pair.call("proportional_width", code, results=1)
				invoke(pair, code)
				events = pair.original.events
				if code < 0x20 or code > 0xffff:
					require(not width and not events)
					continue
				require(width == (8 if code < 0x81 else 16))
				require(pair.original.read(DRAW+28) == 0x08052094)
				if code < 0x80:
					require(events[0][9] == PAINT + 32*(code == 0x7f))
				elif not (0x81 <= code >> 8 <= 0xfe and 0x40 <= (code & 255) <= 0xfe):
					require(not events and pair.original.read(INVALID, 32) == 0)
				else:
					require(events[0][1] == GLYPH and events[0][3:] == (32, 0))
					if code in (0x817e, 0x817f):
						require(events[0][2] == 0x62d000+62*32)
					require(events[1][9] == GLYPH)
		# Transfer all 32 synthetic bytes through the real polled SPI reader.
		pair.write(TARGET, 0)
		pair.write(PANEL, 0x9341, 2)
		pair.write(X, pack("<hh", 1, 1))
		pair.write(CLIP, pack("<4h", 0, 0, 17, 18))
		pair.write(0x20002888, 0)
		data = bytes((i*37) & 255 for i in range(32))
		pair.feed(0x40003808, [2, 1]*36)
		pair.feed(0x4000380c, [0]*4+list(data))
		with lcd(pair):
			invoke(pair, 0x8240)
			require(pair.original.cpu.mem_read(GLYPH, 32) == data)
			require(pair.original.read(X, 2) == 17)


def verify(pair):
	support(pair)
	ordinary(pair)
	external(pair)
