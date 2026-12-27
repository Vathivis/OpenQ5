"""Check checksum exclusions, stale data, byte order, readback and all 25 cell offsets."""
from random import Random

from machine import require
import reports

MIRROR = 0x20009a28


def configure(pair):
	def write(m, offset, pointer, count, _):
		value = bytes(m.cpu.mem_read(pointer, count))
		m.events.append(("store", offset, value, m.read(MIRROR+offset, count)))

	def read(m, offset, pointer, count, _):
		m.events.append(("load", offset, count, m.read(MIRROR+offset, count)))
		# Deliberately disagree with the write. Stock leaves the mirror alone.
		m.write(pointer, bytes([0xab])*count)

	pair.mock("nv_write", write)
	pair.mock("nv_read", read)


def verify(pair):
	with pair.intercept("nv_read", "nv_write", "buffer_write"):
		verify_mirror(pair)


def verify_mirror(pair):
	rng = Random(0x37db0)
	pair.reset(rng.randbytes(65536))
	configure(pair)
	reports.configure(pair, True)
	hooks = [m.trace_writes(MIRROR, 2048) for m in pair.machines]
	for content in [bytes(1100), bytes([255])*1100, *(rng.randbytes(1100) for _ in range(24))]:
		pair.write(MIRROR, content)
		expected = (sum(content) - content[104]) & 255
		for previous in [expected ^ 255, expected]:
			pair.write(MIRROR+104, previous, 1)
			require(pair.call("settings_checksum", results=1) == expected)
			pair.call("refresh_checksum")
			require(pair.original.read(MIRROR+104, 1) == expected)
			require(len(pair.original.events) == (0 if previous == expected else 2))
	for name in ["nv_int32", "nv_float"]:
		for offset in (0, 1, 0x46, 0x348, 0x546, 2044):
			for value in [0, 0xffffffff, 0x7fffffff, 0x80000000, 0x7fc00000, 0x3f800000, rng.getrandbits(32)]:
				pair.call(name, offset, value)
				require(pair.original.read(MIRROR+offset) == value)
	for cell in range(25):
		value = rng.getrandbits(32)
		pair.call("store_mesh_cell", value, cell)
		require(pair.original.read(MIRROR+0x546+4*cell) == value)
	for _ in range(2):
		pair.call("mesh_reset")
		require(pair.original.read(MIRROR+0x546, 100) == 0)
		require(reports.output(pair.original) == b"Info:Resetting Z correction\n")
		require(len(pair.original.events) == 3+25*3)
	for m, hook in zip(pair.machines, hooks):
		m.cpu.hook_del(hook)
