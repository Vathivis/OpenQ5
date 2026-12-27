"""Compare synthetic bitmap streams, draw callbacks and clipped rows."""
from contextlib import contextmanager
from itertools import product
from random import Random
from struct import pack
from unittest.mock import patch

import unicorn as uc
from unicorn import arm_const as arm

from build import IMPORTS
from display_bus import lcd, PANEL
from display_shapes import CLIP, MODE, samples
from machine import require

SOURCE, PALETTE, DRIVER = 0x20004000, 0x20005000, 0x20006000
TARGET = 0x2000ce4c


@contextmanager
def callbacks(pair, handlers):
	"""Use the same synthetic Thumb callback addresses in both machines."""
	hooks = []
	addresses = {}
	try:
		for i, (name, handler) in enumerate(handlers.items()):
			pc = IMPORTS + 0xd00 + 4*i
			addresses[name] = pc | 1
			for m in pair.machines:
				m.handlers[name] = handler
				hooks.append((m, m.cpu.hook_add(uc.UC_HOOK_CODE, m.service, name, pc, pc)))
		yield addresses
	finally:
		for m, hook in hooks:
			m.cpu.hook_del(hook)
		for m in pair.machines:
			for name in handlers:
				m.handlers.pop(name, None)


def stack(m, count):
	sp = m.cpu.reg_read(arm.UC_ARM_REG_SP)
	return tuple(m.read(sp+4*i) for i in range(count))


def direct(pair, bias, *args):
	# Vary the stock caller's callee-saved R6. Machine.run checks preservation.
	run = pair.original.run

	def seed(entry, argv, registers, *rest):
		registers = list(registers)
		registers[6] = bias & 0xffffffff
		return run(entry, argv[:9], registers, *rest)

	with patch.object(pair.original, "run", seed):
		pair.call("display_bitmap", *args, bias)


def verify(pair):
	rng = Random(0x5e838)
	pair.reset(rng.randbytes(65536))
	pair.write(TARGET, 0)
	pair.write(CLIP, pack("<4h", 3, 5, 15, 11))
	data = bytes((0x00, 0x13, 0xf0, 0x07, 0x55, 0x11, 0x80, 0x00))*32
	pair.write(SOURCE, data)
	pair.write(PALETTE, rng.randbytes(512))
	with lcd(pair):
		for panel, depth, mode, bias in product((0x8989, 0x9341), (0, 1, 2, 4, 8, 16, 17), range(8), (-4, 1, 248)):
			pair.write(PANEL, panel, 2)
			pair.write(MODE, mode, 1)
			skip = 7 // depth if depth in (1, 2, 4) else 0
			for table in ((PALETTE,) if depth == 1 else (0, PALETTE)):
				if depth == 16:
					pair.write(SOURCE, bytes(i % 11 if i % 2 == 0 else 0 for i in range(256)))
				else:
					pair.write(SOURCE, data)
				if depth == 1 and mode & 3 == 1:
					count = sum(1 for i in range(skip, skip+13) if data[i//8] & (128 >> (i%8)))
					samples(pair, 3*count)
				direct(pair, bias, 9, 6, 13, 3, depth, 32, SOURCE, skip, table)
		pair.write(SOURCE, rng.randbytes(256))
		for depth, mode, scale in product((1, 2, 4, 8, 16, 7), (0, 2, 4, 6), ((1, 1), (2, 3), (3, 1))):
			pair.write(MODE, mode, 1)
			for x, y in ((-6, 4), (0, 3), (2, 6), (4, 7), (14, 11), (20, 12)):
				pair.call("draw_bitmap", x, y, 13, 4, *scale, depth, 32, SOURCE, 0 if depth == 16 else PALETTE)
		for depth, scale in product((1, 2, 4, 8), ((1, 1), (2, 2))):
			pair.write(MODE, 1, 1)
			pair.write(SOURCE, b"\xff"*256)
			if depth == 1 and scale == (1, 1):
				samples(pair, 13 * 3)
			pair.call("draw_bitmap", -5, 5, 24, 3, *scale, depth, 32, SOURCE, PALETTE)
		for depth in (1, 2, 4, 8, 16):
			pair.call("draw_bitmap", 5, 5, 0, 1, 1, 1, depth, 32, SOURCE, PALETTE)
			pair.call("draw_bitmap", 5, 5, 1, 0, 1, 1, depth, 32, SOURCE, PALETTE)

	def target(m, *args):
		m.events.append(("bitmap", *args, *stack(m, 6)))

	with callbacks(pair, {"bitmap": target}) as code:
		pair.write(TARGET, DRIVER)
		pair.write(DRIVER, code["bitmap"])
		args = (12, 35, 18, 8, 2, 3, 4, 32, SOURCE, PALETTE)
		pair.call("draw_bitmap", *args)
		require(pair.original.events == [("bitmap", *args)])
