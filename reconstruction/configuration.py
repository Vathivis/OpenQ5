"""Check delta configuration and every probe defaults transaction."""
from itertools import product
from random import Random
from struct import pack

from machine import require
import settings

CONFIG = 0x2000a448
DERIVED = 0x2000a5a4


def verify(pair):
	with pair.intercept("nv_read", "nv_write"):
		verify_mirror(pair)


def verify_mirror(pair):
	rng = Random(0x3f9e8)
	pair.reset(rng.randbytes(65536))
	settings.configure(pair)
	hooks = [m.trace_writes(settings.MIRROR, 2048) for m in pair.machines]
	# Vary the two delta selectors independently. A one-byte write to the
	# correction switch must leave its high byte and the saved grid intact.
	for mode, flag in product((0, 3, 4, 5, 6), (0, 1, 2)):
		pair.write(CONFIG, rng.randbytes(0x200))
		pair.write(CONFIG+4, mode, 1)
		pair.write(DERIVED+0x7e, flag, 1)
		pair.write(settings.MIRROR, rng.randbytes(2048))
		pair.write(settings.MIRROR+0x3dc, 0xabcd, 2)
		grid = pair.original.read(settings.MIRROR+0x546, 100)
		pair.call("store_probe_defaults")
		count = sum(e[0] == "store" for e in pair.original.events)
		require(count == 32 + 2*(flag == 1) + 15*(mode == 3), mode, flag, count)
		require(pair.original.read(settings.MIRROR+0x3dc, 2) == 0xab00)
		require(pair.original.read(settings.MIRROR+0x546, 100) == grid)
	for mode, count, bed, reset in product((0, 3, 5), (0, 1, 2, 255), (0, 1, 2), (0, 1)):
		pair.write(0x20000000, rng.randbytes(65536))
		pair.write(CONFIG+4, mode, 1)
		pair.write(CONFIG+0x74, bytes([count, bed]))
		pair.write(DERIVED+0x7e, int(mode in (3, 5)), 1)
		previous = pair.original.read(settings.MIRROR+0x546, 100)
		pair.call("settings_store", reset)
		require(pair.original.read(settings.MIRROR+0x546, 100) == previous)
		require(pair.original.read(settings.MIRROR+0x69, 1) == 16)
		data = pair.original.cpu.mem_read(settings.MIRROR, 1100)
		require(data[104] == (sum(data)-data[104]) & 255)
		require(pair.original.events.count(("write", 0x40003000, 4, 0xaaaa)) ==
			(count if count < 128 else 0))
	for m, hook in zip(pair.machines, hooks):
		m.cpu.hook_del(hook)
	for mode, count, kind, bed in product((0, 2, 3, 4, 5, 6), (0, 1, 2, 127, 128, 255),
			(100, 101, 102, 103), (0, 1, 2)):
		pair.write(CONFIG, rng.randbytes(0x200))
		pair.write(CONFIG+4, bytes([mode, kind]))
		pair.write(CONFIG+0x74, bytes([count, bed]))
		pair.call("derive_config")
		require(pair.original.read(DERIVED+0x7e, 1) == (3 <= mode <= 5))
		if mode == 3:
			require(pair.original.cpu.mem_read(DERIVED+0x3c, 12) == pack("<3f", 210, 330, 90))
