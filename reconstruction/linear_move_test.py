"""Direct G0/G1 preparation, limits and coordinate save comparisons."""
from itertools import product
from random import Random
from struct import pack

from bed import FLAGS, MOTION, floats
from configuration import CONFIG, DERIVED
from machine import require
from reload import COMMAND, MIRROR, TOOL
import reports
from travel import CURRENT, DEST, FEED, PLANNED, SAVED, fixture


def request(pair, fields, x=1.25, y=-2, z=20, e=0, f=3000):
	pair.write(COMMAND, pack("<6H5f", 4 | fields, 0, 0, 0, 1, 0, x, y, z, e, f))
	return pair.call("linear_move", COMMAND, results=1)


def axes(pair, rng):
	fixture(pair, rng)
	initial = bytes(pair.original.cpu.mem_read(MOTION, 0x200))
	for mask, inches, relative, emode, rotation, has_feed in product(range(16), *[(0, 1)]*5):
		pair.write(MOTION, initial)
		pair.write(MOTION+0x108, bytes((inches, 0, relative, emode)))
		pair.write(FLAGS, bytes((32*rotation, 32, 0, 0)))
		pair.write(MOTION+0x128, pack("<f", 0.9))
		pair.write(0x20001cd4, pack("<f", -0.75))
		result = request(pair, (mask << 3) | (has_feed << 8), 0.1, -0.625, 0.0625, 0.675, 2476.5)
		require(result == int(bool(mask)))
		if not has_feed:
			require(pair.original.read(FEED) == floats(13.75)[0])
		# Missing axes keep the two distinct coordinate arrays unchanged.
		for i in range(3):
			if not (mask & 1 << i):
				for address in (CURRENT, SAVED):
					index = address-MOTION+4*i
					require(pair.original.cpu.mem_read(address+4*i, 4) == initial[index:index+4])


def filament(pair, rng):
	fixture(pair, rng)
	pair.write(FLAGS+1, 32, 1)
	for relative, minimum, current, override, dry in product((0, 1), (20, 20.000002, 30, 175), (19, 20, 175, 201), (0, 128), (0, 8)):
		pair.write(MOTION+0x10a, bytes([0, relative]))
		pair.write(CONFIG+0x60, pack("<f", minimum))
		pair.write(TOOL+0x38, pack("<f", current))
		pair.write(FLAGS+1, bytes([32 | override, 0, dry]))
		pair.write(MOTION+0x128, pack("<f", 1))
		for target in (-2000.0002, -2000, -0.25, 0, 0.5, 2000, 2000.0002):
			pair.write(PLANNED+12, 0)
			result = request(pair, 64, e=target)
			pos = pair.original.read(PLANNED+12)
			dest = pair.original.read(DEST+12)
			require(result == int(dest != pos))
			if dry or (minimum > 20 and current < minimum and not override):
				require(not result)
			if dry or relative:
				require(pos == 0)
	for relative, inches, flow in product((0, 1), (0, 1), (0, 0.5, 1.25, 2)):
		pair.write(MOTION+0x108, bytes([inches, 0, relative, 0, 0, 160, 0, 0]))
		pair.write(MOTION+0x128, pack("<f", flow))
		for value, previous in product((0.125, -7, 1999.9999, 2000, 2001, 1e20), (0, 35, 0xffffffff, 0x80000000)):
			pair.write(PLANNED+12, previous)
			request(pair, 64, e=value)


def boundaries(pair, rng):
	fixture(pair, rng)
	initial = bytes(pair.original.cpu.mem_read(MOTION, 0x200))
	for mode, bypass, page, rotation, correction in product((0, 3, 5), (0, 32), (0, 34), (0, 32), (0, 1)):
		pair.write(CONFIG+4, mode, 1)
		pair.write(0x2000288e, page, 1)
		pair.write(DERIVED+0x7e, correction, 1)
		for x, y, z in ((60, 80, 0), (100, 0, 200.1749), (101, 0, 1), (0, 0, 200.1751), (1, 2, -300), (0, 0, -300.125)):
			pair.write(MOTION, initial)
			pair.write(MOTION+0xf0, bytes(12))
			pair.write(MOTION+0x108, bytes(4))
			pair.write(FLAGS, bytes((rotation, bypass, 0, 0)))
			pair.write(MOTION+0x128, pack("<f", 1))
			result = request(pair, 0x178, x, y, z, 1.75, 2350)
			inside = x*x+y*y <= 10000 and (-300 if page == 34 else 0) <= z <= 200.175
			accepted = mode != 3 or bypass or inside
			require(bool(result) == bool(accepted))
			if not accepted:
				require(reports.output(pair.original).startswith(b"X:"))
				require(pair.original.read(DEST+12) == pair.original.read(PLANNED+12))


def nonfinite(pair, rng):
	fixture(pair, rng)
	pair.write(FLAGS, bytes((32, 32, 0, 8)))
	for axis, bits, inches, relative in product(range(3), (0x7f800000, 0xff800000, 0x7fc00000,
			0xff800001, 0xffffffff), (0, 1), (0, 1)):
		pair.write(MOTION+0x108, bytes((inches, 0, relative, 0)))
		pair.write(SAVED, pack("<3f", 2, 10, 125))
		pair.write(COMMAND, pack("<6H3I", 4 | (8 << axis), 0, 0, 0, 1, 0, bits, bits, bits))
		require(pair.call("linear_move", COMMAND, results=1) == 1)
		if axis == 0 and bits == 0x7fc00000 and inches and not relative:
			require(pair.original.read(DEST) == 0x80000000)


def auto_retract(pair, rng):
	fixture(pair, rng)
	def retract(m, tool, reverse, switching, _):
		m.events.append(("retract", tool, reverse, switching))
	with pair.intercept("firmware_retract"):
		pair.mock("firmware_retract", retract)
		for xyz, extruder, inches in product((0, 1), repeat=3):
			pair.write(MOTION+0x108, bytes([inches, 0, xyz, extruder]))
			pair.write(FLAGS+2, 2, 1)
			for value in (-100, -1.25, -0.00001, 0, 0.00001, 1.25, 100):
				before = bytes(pair.original.cpu.mem_read(MOTION, 0x200))
				require(request(pair, 0x140, e=value, f=1600) == 0)
				ref = 0 if xyz or extruder else int(value*367*(25.4 if inches else 1))
				require(pair.original.events == [("retract", TOOL, int(value < ref), 0)])
				require(pair.original.cpu.mem_read(MOTION, 0x200) == before)
	# Exercise the real retract and recover path, down to the requested steps.
	pair.write(FLAGS+2, 2, 1)
	pair.write(TOOL+0x98, 0, 1)
	pair.write(MIRROR+992, pack("<7f", 1, 2, 20, 0, 0.5, 0.75, 30))
	pair.write(MOTION+0x128, pack("<f", 1))
	with pair.intercept("probe_move"):
		pair.mock("probe_move", lambda m, x, y, z, e: m.events.append(("steps", x, y, z, e)))
		for value, count in ((-1, -367), (1, 551)):
			require(request(pair, 64, e=value) == 0)
			require(pair.original.events == [("steps", 0, 0, 0, count & 0xffffffff)])


def save(pair, rng):
	fixture(pair, rng)
	with pair.intercept("wait_motion"):
		pair.mock("wait_motion", lambda m, *_: m.events.append(("wait",)))
		for rotation, correction in product((0, 32), (0, 1, 2)):
			pair.write(FLAGS, rotation, 1)
			pair.write(DERIVED+0x7e, correction, 1)
			for _ in range(32):
				pair.write(PLANNED, pack("<4i", *(rng.randint(-30000, 30000) for i in range(4))))
				pair.write(FEED, pack("<f", rng.uniform(-5, 300)))
				pair.call("save_coordinates")
				m = pair.original
				require(m.events == [("wait",)])
				require(m.cpu.mem_read(MOTION+0x1d4, 12) == m.cpu.mem_read(CURRENT, 12))
				require(m.read(MOTION+0x1e4) == m.read(FEED))


def verify(pair):
	rng = Random(0x15ea4)
	with pair.intercept("buffer_write"):
		axes(pair, rng)
		filament(pair, rng)
		boundaries(pair, rng)
		nonfinite(pair, rng)
		auto_retract(pair, rng)
		save(pair, rng)
