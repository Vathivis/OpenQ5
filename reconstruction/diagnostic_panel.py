"""Capture actual FSMC writes from the F103 diagnostic into a test display."""
from struct import pack
import zlib

import unicorn as uc

from diagnostic_f103 import OUT, STEM, check

COMMAND, DATA = 0x6001fffe, 0x60020000
FSMC = 0xa0000000
AHB, D, C = 0x40021014, 0x40011400, 0x40011000
WIDTH, HEIGHT = 320, 240
# The owner saw DIAG-01 upside down. Model that mounting for either
# supported ID. Only the two landscape settings are used by the Q5.
DIAG01_MODE = {0x9341: 0xe8, 0x8552: 0xa4}


class Panel:
	def __init__(self, board, identifier):
		self.board, self.identifier = board, identifier
		self.command = self.pixels = self.remaining = 0
		self.reg = {}
		self.inverted = None
		self.screen = [None]*(WIDTH*HEIGHT)
		self.ids = []
		u = board.u
		for base, length in ((COMMAND & ~4095, 8192), (FSMC, 4096)):
			u.mem_map(base, length, uc.UC_PROT_READ | uc.UC_PROT_WRITE)
			u.hook_add(uc.UC_HOOK_MEM_WRITE, self.write, begin=base, end=base+length-1)
			u.hook_add(uc.UC_HOOK_MEM_READ, self.read, begin=base, end=base+length-1)

	def read(self, u, access, addr, width, value, _):
		check(addr == DATA and width == 2 and self.command in (0xd3, 4))
		check(self.board.get(C+12) & 64 and self.board.get(FSMC) == 0x1011)
		result = 0 if self.command == 0xd3 and self.identifier != 0x9341 else self.identifier
		self.board.put(addr, (0, 0, result >> 8, result & 255)[self.index], width)
		self.index += 1

	def write(self, u, access, addr, width, value, _):
		if addr in (FSMC, FSMC+4):
			check(width == 4 and self.board.get(AHB) & 256)
			check(value in ((0, 0x1011) if addr == FSMC else (0x702,)))
			return
		check(width == 2 and addr in (COMMAND, DATA))
		if addr == COMMAND:
			check(self.remaining == 0 and value in (0xd3, 4, 0x11, 0x36, 0x3a, 0x29, 0x2a, 0x2b, 0x2c))
			self.command, self.index = value, 0
			if value in (0xd3, 4):
				self.ids.append(value)
			elif value == 0x2c:
				check(self.inverted is not None, "Missing LCD address mode")
				x0, x1 = self.reg[0x2a] >> 16, self.reg[0x2a] & 65535
				y0, y1 = self.reg[0x2b] >> 16, self.reg[0x2b] & 65535
				check(0 <= x0 <= x1 < WIDTH and 0 <= y0 <= y1 < HEIGHT)
				self.start, self.w = y0*WIDTH+x0, x1-x0+1
				self.remaining = self.w*(y1-y0+1)
			else:
				self.reg[value] = 0
		elif self.command == 0x2c:
			check(self.remaining > 0)
			y, x = divmod(self.index, self.w)
			# Reverse the position on the whole panel, including for a
			# single changed glyph in a small address window.
			index = self.start+y*WIDTH+x
			self.screen[-1-index if self.inverted else index] = value
			self.pixels += 1
			self.remaining -= 1
			self.index += 1
		else:
			check(self.command in (0x2a, 0x2b, 0x36, 0x3a) and value < 256)
			if self.command == 0x36:
				change = value ^ DIAG01_MODE[self.identifier]
				check(change in (0, 0xc0), "Unexpected landscape address mode", hex(value))
				self.inverted = change == 0
			self.reg[self.command] = self.reg[self.command] << 8 | value

	def png(self):
		# Direct RGB565 framebuffer export, with no redrawing or added text.
		def chunk(tag, body):
			return pack(">I", len(body))+tag+body+pack(">I", zlib.crc32(tag+body))
		data = bytearray()
		for y in range(HEIGHT):
			data.append(0)
			for value in self.screen[y*WIDTH:(y+1)*WIDTH]:
				data.extend(((value >> 11)*255//31, ((value >> 5) & 63)*255//63, (value & 31)*255//31))
		header = pack(">2I5B", WIDTH, HEIGHT, 8, 2, 0, 0, 0)
		return b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR", header)+chunk(b"IDAT", zlib.compress(data))+chunk(b"IEND", b"")


def check_previous_orientation(panel):
	# Exercise the old mode on the display model alone. The address
	# window and pixel order must both rotate, including on a partial draw.
	def send(command, *values):
		panel.write(None, None, COMMAND, 2, command, None)
		for value in values:
			panel.write(None, None, DATA, 2, value, None)

	send(0x36, DIAG01_MODE[panel.identifier])
	send(0x2a, 0, 8, 0, 9)
	send(0x2b, 0, 4, 0, 5)
	send(0x2c, 1, 2, 3, 4)
	for y in range(2):
		start = (HEIGHT-6+y)*WIDTH + WIDTH-10
		check(panel.screen[start:start+2] == ([4, 3] if y == 0 else [2, 1]),
			"DIAG-01 window did not rotate")


def tests(board, raw, names):
	screens = []
	for identifier, mode, colors in ((0x9341, 0x28, 0x55), (0x8552, 0x64, 5)):
		b = board(raw, names, display=identifier)
		panel = b.panel
		b.exchange()
		check(b.exchange(b"LCD?\n") == b"LCD ID:%04X 320X240\r\nok\r\n" % identifier)
		check(panel.ids == ([0xd3] if identifier == 0x9341 else [0xd3, 4]))
		check(panel.reg[0x36] == mode and panel.reg[0x3a] == colors)
		check(not panel.remaining and None not in panel.screen and b.get(D+12) & (1 << 13))
		check(panel.screen[0] == 0x572f and panel.screen[-1] == 0x11a7, "Header stripe is not at top left")
		check(b.get(0xe000e010) == 1 and b.get(0xe000e014) == 0xffffff)
		initial = panel.png()
		pixels = panel.screen.copy()
		count = panel.pixels
		b.tick = True
		b.exchange()
		check(panel.pixels == count)
		b.sensors.touch.update({0xd0: 1770, 0x90: 2119})
		b.tick = True
		b.exchange()
		check(0 < panel.pixels-count < 5000 and panel.png() != initial)
		changed = [divmod(i, WIDTH) for i, pixel in enumerate(panel.screen) if pixels[i] != pixel]
		check(changed and all(220 <= y < 227 and 164 <= x < 314 for y, x in changed),
			"Touch update outside the displayed row")
		screens.append(initial)
		b.sensors.touch[0x90] = 0
		b.tick = True
		b.exchange()
		check(panel.png() == initial)
		check_previous_orientation(panel)
	check(screens[0] == screens[1])
	(OUT/(STEM+"-screen.png")).write_bytes(screens[0])
	b = board(raw, names, display=0x9325)
	b.exchange()
	check(b.exchange(b"LCD?\n") == b"LCD ID:9325 UNSUPPORTED\r\nok\r\n")
	check(not b.panel.pixels and not b.get(FSMC) and not b.get(D+12) & (1 << 13))
	return dict(recognized=2, skipped=1, initial_pixels=count, touch_refreshes=4)
