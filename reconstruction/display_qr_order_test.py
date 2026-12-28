"""Compare finder, separator, timing and format cells in drawing order."""
from contextlib import contextmanager, ExitStack
from itertools import product

import unicorn as uc

from display_qr_grid_test import GRID, LEVEL, SIZE
from display_qr_test import VERSION, install
from machine import require


@contextmanager
def record(m):
	def write(u, action, address, width, value, data):
		require(width == 1 and value in (0x20, 0x30))
		m.events.append((address-GRID, value))

	handle = m.cpu.hook_add(uc.UC_HOOK_MEM_WRITE, write, None, GRID, GRID+0x619)
	m.cpu.ctl_flush_tb()
	try:
		yield
	finally:
		m.cpu.hook_del(handle)
		m.cpu.ctl_flush_tb()


def verify(pair):
	pair.reset()
	near = [8*21+y for y in range(9) if y != 6]
	near.extend(x*21+8 for x in range(7, -1, -1) if x != 6)
	with ExitStack() as stack:
		for m in pair.machines:
			stack.enter_context(record(m))
		for version in range(12):
			pair.reset()
			install(pair)
			pair.write(VERSION, version)
			pair.write(SIZE, 17+4*version)
			pair.call("qr_patterns")
			m = pair.original
			# Three 7x7 stamps and seven groups of six separator cells
			# precede the corner. Other cells can alias it at a larger size.
			corner = 3*49+7*6
			require(m.events[corner] == (7*21+7, 0x20))
			require(m.events[corner+1][0] != 7*21+7)
			require(m.read(SIZE) == (17+4*version if version < 5 else 48))
		for size, level, mask in product((17, 21, 25, 29, 33, 48), range(4), range(8)):
			pair.write(SIZE, size)
			pair.write(LEVEL, level)
			pair.call("qr_format", mask)
			places, values = zip(*pair.original.events)
			far = [21*(size-1-i)+8 for i in range(8)]
			far.extend(8*21+size-8+i for i in range(8))
			require(list(places) == near+far)
			require(values[15:] == values[:8]+(0x30,)+values[8:15])
