"""Check the G0/G1 file position history, power-off screen and empty setup hook."""
from itertools import product
from random import Random

from machine import require

PRINT = 0x200090e0
MENU = 0x2000288e
UI = 0x2000a22c
LABEL = 0x2000aab4


def position(pair, rng):
	for base, active, slot in product((PRINT, 0x20004000), (0, 1, 2, 255), range(20)):
		pair.reset(rng.randbytes(65536))
		value = rng.getrandbits(32)
		start = base+0x8f0
		pair.write(base+0x46c, active, 1)
		pair.write(base+0x460, value)
		pair.write(base+0x940, start+slot*4)
		history = bytearray(pair.original.cpu.mem_read(start, 80))
		pair.call("record_position", base)
		if active:
			history[slot*4:slot*4+4] = value.to_bytes(4, "little")
			slot = (slot+1) % 20
		require(pair.original.cpu.mem_read(start, 80) == history)
		require(pair.original.read(base+0x940) == start+slot*4)


def screen(pair, rng):
	services = ("menu_clear", "text_background", "text_foreground", "display_clear", "draw_text_at")
	def recorder(name, count):
		def record(m, *args):
			m.events.append((name, m.read(MENU, 1), *args[:count]))
		return record

	with pair.intercept(*services):
		for _ in range(32):
			pair.reset(rng.randbytes(65536))
			m = pair.original
			for name, count in zip(services, (0, 1, 1, 0, 3)):
				pair.mock(name, recorder(name, count))
			first = m.read(MENU, 1)
			pair.call("power_off_screen")
			require(m.events == [("menu_clear", first), ("text_background", 1, m.read(UI+4)),
				("text_foreground", 1, m.read(UI+8)), ("display_clear", 1),
				("draw_text_at", 1, m.read(LABEL), 80, 120)])


def verify(pair):
	rng = Random(0x9678)
	position(pair, rng)
	screen(pair, rng)
	for masked in (0, 1):
		pair.call("setup_callback", masked=masked)
