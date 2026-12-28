"""Check grid selection, signed steps, the unaligned mirror and EEPROM transaction order."""
from contextlib import contextmanager
from itertools import product
from random import Random
from struct import pack

from display_dispatch_test import AXES, FLAGS, MACHINE, NOW, STEPS
from display_print_test import bits
from machine import require

MOTION = 0x20001f18
MIRROR = 0x20009a28
MESH = 0x546
CELLS = MIRROR + MESH
INITIAL = tuple(13*(i-12) for i in range(25))


@contextmanager
def mesh_io(pair):
	def store(m, offset, p, count, *_):
		m.events.append(("store", offset, count, m.read(p, count), m.read(MIRROR+offset, count)))

	def read(m, offset, p, count, *_):
		value = m.read(MIRROR+offset, count)
		m.events.append(("read", offset, count, value))
		# The returned value must not overwrite the updated mirror.
		m.write(p, value ^ 0xffffffff, count)

	with pair.intercept("nv_write", "nv_read"):
		pair.mock("nv_write", store)
		pair.mock("nv_read", read)
		yield


def grid(pair, mode):
	pair.write(MACHINE+4, mode, 1)
	pair.write(MOTION+8, pack("<6i", 640, 1280, 64, -128, 256, -512))
	pair.write(STEPS, pack("<3f", 32, 64, 80))
	pair.write(CELLS, pack("<25i", *INITIAL))


def verify(pair):
	rng = Random(0x195fc)
	pair.reset(rng.randbytes(65536))
	with mesh_io(pair):
		for mode, x, y, z in product((0, 1, 3, 4), range(-1, 6), range(-1, 6),
				(-4, -0.03125, 0, 0.03125, 4)):
			grid(pair, mode)
			dx, dy = (8, 8) if mode == 3 else (2, 4)
			pair.call("level_record", bits(dx*(x-2)), bits(dy*(y-2)), bits(z))
			i = max(0, min(4, x)) + 5*max(0, min(4, y))
			expected = list(INITIAL)
			expected[i] = int(INITIAL[i]+z*80)
			offset = MESH+4*i
			value = expected[i] & 0xffffffff
			require(pair.original.events == [("store", offset, 4, value, INITIAL[i] & 0xffffffff),
				("read", offset, 4, value)])
			require(pair.original.cpu.mem_read(CELLS, 100) == pack("<25i", *expected))

		# Integer half pitch before conversion matters at each boundary.
		for mode, pitch, dx, dy in product((2, 3), (0, 31, -31, 32, -32), (-0.5, 0, 0.5), range(-1, 6)):
			grid(pair, mode)
			pair.write(STEPS, pack("<3f", 1, 1, 1))
			pair.write(MOTION+8, pack("<6i", pitch, 0, pitch, 0, pitch, 0))
			x = dy*pitch-int(pitch/2)+dx
			pair.call("level_record", bits(x), bits(4*pitch-x), bits(-0.25))

		for _ in range(512):
			grid(pair, rng.choice((3, 3, 0, 1, 2, 255)))
			pair.write(MOTION+8, pack("<6i", *(rng.randint(-12000, 12000) for _ in range(6))))
			pair.write(STEPS, pack("<3f", *(rng.uniform(10, 450) for _ in range(3))))
			pair.write(CELLS, rng.randbytes(100))
			pair.call("level_record", *(bits(rng.uniform(-105, 105)) for _ in range(3)))

		# Action 5012 commits the difference, requests a lift and clears the edit.
		with pair.intercept("millis"):
			pair.mock("millis", lambda *_: NOW)
			grid(pair, 3)
			pair.write(AXES, pack("<2f", -8, 16))
			pair.write(FLAGS+20, bits(0.5))
			pair.write(FLAGS+2, 0, 1)
			pair.call("ui_action", 0, 5012, 0)
			m = pair.original
			require(m.read(CELLS+4*21) == INITIAL[21]+40)
			require(m.read(FLAGS+2, 1) == 1 and not m.read(FLAGS+20))
			require(m.read(FLAGS+4) == (NOW+30000) & 0xffffffff)
