"""Read repeated identifiers from the simulated UART and recover symbols from LCD writes."""
from collections import Counter
from contextlib import ExitStack
from struct import pack

from elftools.elf.elffile import ELFFile
import unicorn as uc

import build
from card_job_test import Services
from display_identifier_board import ALPHA, LOWER, STRINGS, packet, periodic
from display_identifier_model import decode
from display_leveling import PAGE, UI
from display_link_test import FLAGS, TEXT
from display_network_linked import ICONS, PanelPixels, object_at
from display_panel_linked import HOME_SMALL, HOME_KEYS, TOOL_KEYS, test_flash
from display_prompts import DIALOG
from display_reset_board import PanelDevice
from display_resources_linked import PanelResources, ROM
from display_storage_test import POOL
from display_targets_board import press
from machine import FLASH, Machine, REGS, SRAM, difference, require
from sd_board_mount import Volume


WINDOW = FLAGS+4
BLANK = bytes(20)
PLANNER = ((SRAM, 0x1324), (SRAM+0x1f18, 0x200), (SRAM+0xce68, 12))


class StatusPanel(PanelDevice):
	def __init__(self, sections, entries):
		self.resources = PanelResources(Machine(sections, {}), entries)
		self.extra = {FLASH+0x25884: b"%d/%d\0", FLASH+0x2582c: b"%u\0", FLASH+0x254c8: b"%u\0"}
		self.extra.update({FLASH+k: v.encode()+b"\0" for k, v in STRINGS.items()})
		icons = [(name, 32, 35) for name in HOME_SMALL]
		keys = HOME_KEYS+TOOL_KEYS+(0x49b2c,)+ICONS
		icons.extend((name, 78, 104) for name in dict.fromkeys(keys))
		self.files = test_flash(self.extra, icons, 0)
		self.files.update({0: pack("<I", 0xaa558761), 0x600000: bytes(4)})


def snapshot(m):
	return b"".join(m.cpu.mem_read(start, size) for start, size in PLANNER)


def cache(m):
	h = m.read(WINDOW, 2)
	require(h and m.read(POOL+22+6*h, 2) == 52)
	window = object_at(m, h)
	require(m.read(window+16) == FLASH+0x4a0c9)
	return bytes(m.cpu.mem_read(window+32, 20))


def boot(stack, sections, entries):
	volume = Volume(5000, 1, 2048)
	board = Services(sections, entries, bytes(2048), False)
	board.connect(stack, StatusPanel(sections, entries), volume, volume.blocks, False)
	calls = Counter()

	def count(u, pc, width, name):
		calls[name] += 1
		if name == "encode":
			require(board.m.read(PAGE, 1) == 23 and board.m.string(u.reg_read(REGS[1])) == board.m.string(TEXT))

	with (build.OUT/board.executable).open("rb") as stream:
		names = build.symbols(ELFFile(stream))
	for key in ("draw", "encode"):
		board.at(names["openq5_identifier_"+key] & ~1, count, key)
	board.start(0x5c)
	board.check()
	board.send(b"M115\n")
	board.m.write(UI+0x219, 1, 1)
	# Make the step ring, head, total and old generator pointers read-only.
	board.u.mem_protect(SRAM, 4096, uc.UC_PROT_READ)
	return board, calls


def protected(board, expected):
	after = snapshot(board.m)
	if after != expected:
		raise AssertionError("Unexpected planner or QR state change", difference(expected, after))
	require(not board.visits["q5_qr_encode"] and not board.visits["q5_qr_payload"])
	require(not board.visits["q5_relative_move"] and not board.interrupts["tim2_irq"])
	board.check()


def refresh(board):
	board.m.events.clear()
	board.call("menu_23_refresh", ())


def raster(m, field, side, opening=False, advance=5):
	"""Recover the symbol and verify all 36,481 pixels in the cleared box."""
	pixels = PanelPixels().apply(m.events)
	text = field.split(b"\0", 1)[0]
	require(cache(m) == text.ljust(20, b"\0") and m.read(FLAGS+1, 1) == bool(text))
	pitch = 6 if side == 21 else 5
	image = bytearray(80)
	image[0] = side
	for y in range(side):
		for x in range(side):
			if pixels.pixel(40+pitch*x, 55+pitch*y) == 0:
				i = side*y+x
				image[1+i//8] |= 1 << (i%8)
	decode(image, field)
	left = 15 if opening else 10
	visible = min(len(text), (201-left)//advance)
	for y in range(35, 226):
		for x in range(10, 201):
			dark = 0
			if 40 <= x < 40+side*pitch and 55 <= y < 55+side*pitch:
				i = (y-55)//pitch*side+(x-40)//pitch
				dark = image[1+i//8] & (1 << (i%8))
			elif 200 <= y < 205 and left <= x < left+advance*visible and (x-left)%advance < 4:
				code = text[(x-left)//advance]
				if not 32 <= code <= 126:
					code = ord("?")
				row = m.read(ROM+0x100+5*(code-32)+y-200, 1)
				dark = row & (0x80 >> ((x-left)%advance))
			color = 0 if dark else 0xffff
			require(pixels.pixel(x, y) == color, "Panel pixel", x, y, color, pixels.pixel(x, y))
	return bytes(image)


def usage(m):
	return m.read(POOL), m.read(POOL+12, 2)


def verify(sections, entries):
	with ExitStack() as stack:
		b, calls = boot(stack, sections, entries)
		m = b.m
		initial = snapshot(m)
		base = usage(m)
		symbols = {}
		pictures = clears = skipped = 0

		def picture(field, side, opening=False, advance=5):
			nonlocal pictures, clears
			symbol = raster(m, field, side, opening, advance)
			require(symbols.setdefault(field, symbol) == symbol)
			pictures += bool(side)
			clears += not side
			require(calls["encode"] == pictures)
			protected(b, initial)

		def unchanged():
			nonlocal skipped
			refresh(b)
			require(not m.events and calls["encode"] == pictures)
			skipped += 1
			protected(b, initial)

		# Enable the optional page via its configuration input.
		packet([b], ALPHA, split=13)
		press([b], 180, 125, 12)
		press([b], 180, 160, 22)
		previous = usage(m)
		press([b], 180, 160, 23)
		picture(ALPHA, 21, True)
		allocated = usage(m)
		unchanged()
		# No blank packet intervenes. The new label must not reuse the old grid.
		packet([b], LOWER)
		periodic([b])
		picture(LOWER, 25)
		packet([b], LOWER)
		unchanged()
		short = b"Q5-test\0".ljust(20, b"a")
		for field, side in ((b"wxyz"*5, 25), (ALPHA, 21), (BLANK, 0), (LOWER, 25),
				(b"\xe0\xa1"*10, 21), (b"c"*10+b"\x7f\n"+b"x"*8, 25), (short, 21)):
			packet([b], field)
			refresh(b)
			picture(field, side)
			unchanged()
		packet([b], short[:8].ljust(20, b"z"))
		unchanged()
		# Close and recreate the page twice. The GUI allocator recovers the
		# 20-byte cache and a new window always repaints its own identifier.
		for field, side in ((LOWER, 25), (ALPHA, 21)):
			press([b], 265, 160, 22)
			require(usage(m) == previous)
			packet([b], field)
			press([b], 180, 160, 23)
			require(usage(m) == allocated)
			picture(field, side, True)
		# Cancel a network restart and repaint the same identifier on return.
		press([b], 260, 90, 21)
		require(m.read(DIALOG, 1) == 6)
		press([b], 210, 135, 23)
		require(usage(m) == allocated and not m.read(FLAGS, 1))
		picture(ALPHA, 21, True)
		unchanged()
		# Widen the advance of the generated font without changing its bitmap.
		# Nineteen visible letters now fit. Decode all twenty from the symbol.
		wide = b"ABCX"*5
		require(m.read(ROM+17, 1) == 5)
		m.write(ROM+17, 10, 1)
		try:
			packet([b], wide)
			refresh(b)
			picture(wide, 21, advance=10)
			unchanged()
		finally:
			m.write(ROM+17, 5, 1)
		for page in (22, 12, 1):
			press([b], 265, 160, page)
		require(usage(m) == base and not b.masked and b.disk.blocks == b.volume.blocks)
		protected(b, initial)
		return dict(draw_calls=calls["draw"], codes=pictures, clears=clears, skipped=skipped,
			pixels=(pictures+clears)*191*191, page_bytes=allocated[1], min_free=m.read(POOL+16, 2))
