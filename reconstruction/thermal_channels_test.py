"""Check channel selection, initial values, padding, PID bounds and error masks."""
from itertools import product
from random import Random
from struct import pack

from machine import require

CONFIG = 0x2000a448
DERIVED = 0x2000a5a4
TOOLS = 0x20001324
BED = 0x200016cc
TABLE = 0x20001724
PINS = 0x2000cdcc


def channels(pair, rng):
	for tools, bed, types in product((0, 1, 2, 3, 4, 5, 6, 7, 127, 128, 255), (0, 1, 2, 255),
			product((1, 101), (100, 102), (0, 255))):
		pair.write(CONFIG + 0x74, bytes([tools, bed]))
		pair.write(CONFIG + 5, bytes(types))
		pair.write(DERIVED + 0x14, rng.randbytes(28))
		for i in range(2, 6):
			pair.write(DERIVED + 0x15 + 3*i, int(i < tools < 128), 1)
		pair.write(PINS, rng.randbytes(8))
		pair.write(TOOLS, rng.randbytes(0x430))
		pair.call("assign_adc_channels")
		pair.call("init_heater_channels")
		if tools in (1, 2):
			require(pair.original.read(TABLE) == TOOLS + 0x30)
			if bed == 1:
				require(pair.original.read(TABLE + 4*tools) == BED)
	for count in (7, 8, 255):
		pair.write(DERIVED + 0x1b, count, 1)
		pair.write(DERIVED + 0x1e, 0, 1)
		pair.write(CONFIG + 0x74, bytes([1, 1]))
		pair.write(CONFIG + 5, bytes([1, 1, 1]))
		pair.call("assign_adc_channels")


def verify(pair):
	rng = Random(0x2ebf8)
	pair.reset(rng.randbytes(65536))
	# A Unicorn RAM write hook can change conditional stores in ADC setup.
	channels(pair, rng)
	hooks = [m.trace_writes(TOOLS, 0x430) for m in pair.machines]
	try:
		for tools, bed in product(range(8), (0, 1, 2)):
			pair.write(CONFIG + 0x74, bytes([tools, bed]))
			pair.call("init_heater_channels")
		# A remapped controller must be read through the heater table.
		for tools, bed, value in product((0, 1, 2, 6, 255), (0, 1, 2, 255),
				(0, 0x80000000, 0x42200000, 0x7fc12345, 0xff800000)):
			pair.write(CONFIG + 0x74, bytes([tools, bed]))
			pair.write(TABLE + 4*(tools if tools < 128 else tools-256), 0x20005000)
			pair.write(0x20005008, value)
			require(pair.call("bed_temperature", results=1) == (value if bed == 1 else 0xbf800000))

		for flags in range(256):
			count = flags % 8
			pair.write(DERIVED + 0x34, count, 1)
			for i in range(7):
				h = TOOLS + 0x30 + 0x9c*i if i < 6 else BED
				pair.write(TABLE + 4*i, h)
				pair.write(h + 0x48, flags, 1)
			pair.call("clear_heater_errors")
			for i in range(7):
				h = pair.original.read(TABLE + 4*i)
				require(pair.original.read(h + 0x48, 1) == (flags & 0xe6 if i < count else flags))

		for mode, gain, bounds in product((0, 1, 2, 255), (0., -0., 0.125, -2.5, 33.02, 1e-20, 1e30),
				((0, 0), (255, 0), (0, 255), (123, 80))):
			pair.write(BED + 3, mode, 1)
			pair.write(BED + 0x18, bytes(bounds))
			pair.write(BED + 0x20, pack("<f", gain))
			pair.write(BED + 0x2c, rng.randbytes(8))
			pair.call("heater_integral_limits", BED)
		# Transfer the raw word to avoid quieting a signaling NaN on the host.
		for gain, result in ((0x7f800001, 0x7f800001), (0x05000000, 0x7f800000)):
			pair.write(BED+3, 1, 1)
			pair.write(BED+0x18, bytes([160, 160]))
			pair.write(BED+0x20, gain)
			pair.call("heater_integral_limits", BED)
			require(all(pair.original.read(BED+offset) == result for offset in (0x2c, 0x30)))
	finally:
		for m, a in zip(pair.machines, hooks):
			m.cpu.hook_del(a)
