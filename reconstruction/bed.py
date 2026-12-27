"""Check both correction layouts, fade boundaries, rotation and saved enable flags."""
from itertools import product
from random import Random
from struct import pack, unpack

from machine import require
import reports
import settings

MOTION = 0x20001f18
MODE = 0x2000a44c
FLAGS = 0x20002024
CELLS = 0x20009f6e
MATRIX = 0x2000cd0c
OUT = 0x20000500


def floats(*args):
	return unpack("<" + "I"*len(args), pack("<" + "f"*len(args), *args))


def setup(pair, rng):
	pair.reset(rng.randbytes(65536))
	reports.configure(pair, True)
	settings.configure(pair)
	pair.write(MOTION, pack("<2I8iB", 0, 0, 3440, 6880, 3041, -6082, 4103, -8206, 80, 800, 1))
	pair.write(MOTION+0x2c, pack("<7f", 79.5, 80.5, 80.0, 1.0, 1/79.5, 1/80.5, 1/80))
	pair.write(MOTION+0x8c, pack("<3i", 4321, -1234, 967))
	pair.write(MOTION+0x11c, 103)
	pair.write(MOTION+0x1c0, pack("<3f", 0.41, -0.75, 0.03))
	pair.write(0x20001cd4, pack("<f", -0.12))
	pair.write(CELLS, pack("<25i", *(rng.randint(-80, 80) for _ in range(25))))
	pair.write(MATRIX, pack("<9f", 1, 0.01, 0.02, -0.01, 1, 0.03, -0.02, -0.03, 1))
	pair.write(0x2000a622, 1, 1)
	pair.write(MODE, 3, 1)
	pair.write(FLAGS, 0, 1)


def verify(pair):
	with pair.intercept("nv_read", "nv_write", "buffer_write"):
		verify_mirror(pair)


def verify_mirror(pair):
	rng = Random(0x1a534)
	setup(pair, rng)
	hooks = [m.trace_writes(MOTION+0xd8, 36) for m in pair.machines]
	for flags, delta, sync in product((0, 32, 255), (0, 1), (0, 1)):
		pair.write(FLAGS, flags, 1)
		pair.write(0x2000a622, delta, 1)
		for _ in range(10):
			pair.write(MATRIX, pack("<9f", *(rng.uniform(-1, 1) for _ in range(9))))
			xyz = (rng.uniform(-200, 200) for _ in range(3))
			args = [*floats(*xyz), OUT, OUT+4, OUT+8]
			pair.call("apply_rotation", *args)
			pair.call("undo_rotation", *args)
			pair.call("set_g92_offsets", *floats(*(rng.uniform(-180, 180) for _ in range(3))))
			pair.call("update_current_position", sync)
	for silent in (0, 1):
		pair.call("reset_rotation", silent)
		require(pair.original.cpu.mem_read(MATRIX, 36) == pack("<9f", 1, 0, 0, 0, 1, 0, 0, 0, 1))
	for mode, persist, flag, initial in product((0, 3), (0, 1), (0, 1), (0, 1, 256, 257, 0xffff)):
		pair.write(MODE, mode, 1)
		pair.write(MOTION+0x11c, 77)
		pair.write(settings.MIRROR+0x3dc, initial, 2)
		pair.call("correction_enable" if flag else "correction_disable", MOTION, persist)
		pair.call("correction_report", MOTION)
		require(pair.original.read(MOTION+40, 1) == flag)
		require(pair.original.read(settings.MIRROR+0x3dc, 2) ==
			(flag if persist and (initial & 255) != flag else initial))
	for m, hook in zip(pair.machines, hooks):
		m.cpu.hook_del(hook)
	for mode in (0, 3):
		setup(pair, rng)
		pair.write(MODE, mode, 1)
		for enabled, inhibit in product((0, 1), (0, 64)):
			pair.write(MOTION+40, enabled, 1)
			pair.write(FLAGS, inhibit, 1)
			for z in (-100, 0, 1, 79, 80, 81, 799, 800, 801):
				pair.call("z_correction", MOTION, 101, -202, z, results=1)
		pair.write(FLAGS, 0, 1)
		for _ in range(5):
			pair.write(CELLS, pack("<25i", *(rng.randint(-160, 160) for _ in range(25))))
			for z in (-1, 0, 16, 80, 81, 250, 799, 800, 801):
				for _ in range(20):
					x, y = (rng.randint(-11500, 11500) for _ in range(2))
					pair.call("z_correction", MOTION, x, y, z, results=1)
		for x, y, delta in product((-120, -64.5, 0, 21.5, 64.5, 120), (-92, -0.25, 30, 95), (-0.05, 0, 0.2)):
			pair.call("mesh_edit", MOTION, *floats(x, y, delta))
		for buffered in (True, False):
			reports.configure(pair, buffered)
			pair.call("mesh_list", MOTION, limit=5000000)
			lines = reports.output(pair.original).splitlines()
			require(len(lines) == 25 and all(line.startswith(b"G33 X") for line in lines))
