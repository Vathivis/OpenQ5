"""Compare ordered halfword commands, coordinate writes and synthetic LCD reads."""
from contextlib import contextmanager
from itertools import product
from random import Random

from machine import require

PANEL = 0x20009a26
COMMAND, DATA = 0x6001fffe, 0x60020000
PANELS = (0x9325, 0x9328, 0x1505, 0x8989, 0x9919, 0x9341, 0, 0xffff)


@contextmanager
def lcd(pair):
	start, size = 0x6001f000, 0x2000
	for m in pair.machines:
		m.banks[start] = bytearray(size)
		m.cpu.mmio_map(start, size, m.port_read, start, m.port_write, start)
	try:
		yield
	finally:
		for m in pair.machines:
			m.cpu.mem_unmap(start, size)
			del m.banks[start]


def check_comparator(pair):
	# A different panel must produce a mismatch on the very first command.
	with lcd(pair):
		pair.rewrite.write(PANEL, 0x9325, 2)
		try:
			pair.call("lcd_begin")
		except AssertionError as error:
			require(error.__cause__ and error.__cause__.args == ("Transaction", 0,
				("write", COMMAND, 2, 0x2c), ("write", COMMAND, 2, 0x22)), error)
		else:
			raise AssertionError("Missed the panel control")
	pair.reset()


def verify(pair):
	rng = Random(0x56612)
	pair.reset(rng.randbytes(65536))
	with lcd(pair):
		for color in (0, 1, 0xf800, 0x07e0, 0x001f, 0x5aa5, 0xffff):
			pair.call("lcd_data", color)
			require(pair.original.events == [("write", DATA, 2, color)])
		for panel in PANELS:
			pair.write(PANEL, panel, 2)
			pair.call("lcd_begin")
			for x, y in product((0, 1, 255, 256, 319, 320, 321, 65535), (0, 239, 240, 241, 65535)):
				pair.call("lcd_cursor", x, y)
				color = rng.randrange(65536)
				pair.feed(DATA, [color ^ 0xffff, color])
				value = pair.call("lcd_read", x, y, results=1)
				require(value == ((color & 31) << 11 | color & 0x7e0 | color >> 11))
				if panel == 0x1505:
					require(pair.original.events[-3] == ("write", COMMAND, 2, 0x2c))
				pair.call("lcd_pixel", x, y, color)
				require(bool(pair.original.events) == (x <= 320 and y <= 240))
				for width, height in ((0, 0), (1, 1), (320, 240), (65535, 32769)):
					pair.call("lcd_window", x, y, width, height)
