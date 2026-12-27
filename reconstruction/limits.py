"""Check stable contacts, independent probe input, travel limits, debug and fan state."""
from itertools import product
from random import Random
from struct import pack

from machine import require
import reports

DERIVED, CONFIG, MOTION = 0x2000a5a4, 0x2000a448, 0x20001f18
STABLE, PREVIOUS, LATCHED = 0x20002100, 0x20002104, 0x20002108
DEBUG, PROBE = MOTION+0x10f, CONFIG+0xbc


def switches(pair, rng):
	for buffered in (False, True):
		reports.configure(pair, buffered)
		pair.write(DEBUG, 64, 1)
		pair.write(DERIVED, bytes(12))
		pair.write(PROBE, 1, 1)
		pair.write(CONFIG+0x124, 0, 1)
		pair.write(STABLE, bytes(12))
		for level, stable in ((1, 0), (0, 0), (1, 0), (0, 0), (0, 128), (0, 128), (1, 0)):
			pair.write(0x40010808, level << 11)
			pair.call("sample_endstops")
			require(pair.original.read(STABLE) == stable)
		require(pair.original.read(LATCHED) == 128)
		pair.call("report_endstops")
		require(reports.output(pair.original) == b"endstops hit: Z-probe state:L " +
			(b"\n" if buffered else b"\r\n"))
		for mask in range(64):
			pair.write(DERIVED+6, bytes((mask >> i) & 1 for i in range(6)))
			pair.write(STABLE, rng.randrange(256))
			pair.write(PROBE, mask & 1, 1)
			pair.call("report_endstops")
		pair.write(DERIVED+6, b"\x02"*6)
		pair.call("report_endstops")
		for _ in range(250):
			pair.write(DERIVED, bytes(rng.randrange(2) for _ in range(12)))
			pair.write(DEBUG, rng.choice([0, 64]), 1)
			pair.write(PROBE, rng.choice([0, 1, 2]), 1)
			pair.write(CONFIG+0x124, rng.randrange(3), 1)
			for addr in (0x4221013c, 0x42210130, 0x4221012c, 0x42220110):
				pair.write(addr, rng.randrange(2))
			pair.write(0x40010808, rng.getrandbits(16))
			pair.call("sample_endstops")
			pair.call("sample_endstops")


def verify(pair):
	with pair.intercept("buffer_write"):
		verify_calls(pair)


def verify_calls(pair):
	rng = Random(0x14c3c)
	pair.reset(rng.randbytes(65536))
	switches(pair, rng)
	for _ in range(40):
		pair.write(CONFIG, rng.randbytes(100))
		pair.call("load_axis_settings")
	for mask, state, bypass in product(range(64), (0, 32, 64, 96), (0, 32)):
		pair.write(DERIVED+12, bytes((mask >> i) & 1 for i in range(6)))
		pair.write(MOTION+0x10c, bytes([state, bypass]))
		pair.write(MOTION+0x17c, pack("<6i", 99, 88, 123, -99, -88, 32))
		for destination in ((-100, -90, -1), (101, 100, 160), (0, 0, 80)):
			pair.write(MOTION+0x9c, pack("<3i", *destination))
			pair.call("clamp_destination")
	for old, new, boost in product((0, 1, 70, 255), (0, 1, 40, 84, 85, 100, 255), (0, 3)):
		pair.write(DERIVED+0x31, 4, 1)
		pair.write(0x2000ce0c, old, 1)
		pair.write(0x2000a22a, boost, 1)
		pair.call("set_fan_duty", new)
		require(pair.original.read(0x2000ce0c, 1) == new)
	for i in range(6):
		pair.write(0x20001724 + 4*i, 0x20001000 + 128*i)
		pair.write(0x20001000 + 128*i, i, 1)
	for count, bed in product((0, 1, 2, 4, 5, 255), (0, 1, 2)):
		pair.write(CONFIG+0x74, bytes([count, bed]))
		pair.write(0x2000ce08, rng.randbytes(6))
		pair.write(0x20001745, 0, 1)
		for i in range(6):
			pair.write(0x2000100c + 128*i, 0x43520000)
		pair.call("clear_heater_targets")
		require(pair.original.read(0x20001745, 1) == 255)
	pair.write(CONFIG+0x74, bytes([1, 1]))
	for buffered in (False, True):
		reports.configure(pair, buffered)
		for mode in (0, 1, 2, 3, 255):
			pair.write(MOTION+0x111, mode, 1)
			pair.call("report_printer_mode")
		for level in (0, 1, 2, 4, 8, 15, 64, 255):
			for value in (0, 8, level):
				pair.write(DEBUG, level, 1)
				pair.write(0x2000100c, 0x43520000)
				pair.call("set_debug_level", value)
				require(pair.original.read(0x2000100c) == (0 if value != level and value & 8 else 0x43520000))
			for flag in ("echo", "info", "errors", "dry_run"):
				pair.write(DEBUG, level, 1)
				pair.call("toggle_debug_" + flag)
