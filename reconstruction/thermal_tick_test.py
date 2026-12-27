"""Check the millisecond task and the complete SysTick path on synthetic RAM."""
from itertools import product
from random import Random

from machine import require

CLOCKS, TICKS, DURATIONS = 0x2000cba4, 0x2000ce74, 0x2000a2e4
PERCENT, SIZE, POSITION = 0x2000cd80, 0x2000953c, 0x20009540
MAX = 0xffffffff


def check_clocks(pair):
	rng = Random(0x22c9c)
	for i, (a, b, near, half) in enumerate(product(
			(0, 1, 2, 255), (0, 1, 2, 255), (0, 4, 5, 994, 995, 999, 1000, MAX),
			(0, 498, 499, 500, 65535))):
		pair.reset(rng.randbytes(65536))
		pair.write(TICKS, (0, 999, 1000, 1001, MAX)[i % 5])
		pair.write(CLOCKS + 0x10, half, 2)
		pair.write(0x200028aa, 65535, 2)
		pair.write(CLOCKS + 1, (0, 1, 2)[i % 3], 1)
		pair.write(CLOCKS + 0x14, near)
		for flag in range(2, 8):
			pair.write(CLOCKS + flag, (i >> (flag-2)) & 3, 1)
			pair.write(CLOCKS + 0x10 + flag*4, MAX)
		for j, enabled in enumerate((a, b)):
			pair.write(CLOCKS + 0xb + j*2, enabled, 1)
			pair.write(CLOCKS + 0x38 + j*4, near)
			pair.write(DURATIONS + 4*j, (1, 0, MAX, 4294968, 24)[(i + 2*j) % 5])
		pair.call("systick_service", masked=i & 1)
		m = pair.original
		require(m.read(0x200028aa, 2) == 0)
		require(m.read(CLOCKS + 0x10, 2) == (half+1 if half < 499 else 0))
		for flag in range(2, 8):
			require(m.read(CLOCKS + 0x10 + flag*4) == (0 if m.read(CLOCKS + flag, 1) == 1 else MAX))

	for i, (pos, total, state, elapsed) in enumerate(product(
			(0, 1, 999, 1000, 1009, 1010, MAX), (0, 1, 1000, MAX),
			(0, 5, 6), (0, 28, 29, 30, MAX))):
		pair.reset()
		pair.write(TICKS, 3000)
		pair.write(POSITION, pos)
		pair.write(SIZE, total)
		pair.write(0x2000288e, state, 1)
		pair.write(0x2000288d, i % 3, 1)
		pair.write(0x2000c82d, i % 2, 1)
		pair.write(0x2000c82b, 255, 1)
		pair.write(CLOCKS + 0xa, (0, 1, 2, 255)[i % 4], 1)
		pair.write(CLOCKS + 0x34, elapsed)
		pair.call("systick_service")
		if total:
			done = (pos*100 // total) & MAX == 100 and state == 5
			seconds = ((elapsed+1) & MAX) if done else 0
			require(pair.original.read(CLOCKS, 1) == (seconds >= 30))
			require(pair.original.read(CLOCKS + 0x34) == (0 if seconds >= 30 else seconds))


def check_irq(pair):
	pair.reset()
	pair.write(TICKS, MAX)
	pair.write(0x2000ce3c, MAX)
	pair.write(POSITION, 150)
	pair.write(SIZE, 150)
	pair.write(0x2000288e, 5, 1)
	pair.write(CLOCKS + 1, 2, 1)
	for j in range(2):
		pair.write(CLOCKS + 0xb + j*2, 1, 1)
		pair.write(DURATIONS + 4*j, 1 + j)
	for tick in range(1000):
		pair.call("systick_irq")
		m = pair.original
		require(m.read(TICKS) == tick == m.read(0x2000ce3c))
		require(m.read(PERCENT) == int((tick+1) / 2000 * 100 + 0.5))
	require(m.read(CLOCKS + 0xc, 1) == 1 and m.read(CLOCKS + 0xd, 1) == 1)
	require(("write", 0x40011014, 4, 32) in m.events)
	for second in range(1, 30):
		pair.write(TICKS, second*1000 - 1)
		pair.call("systick_irq")
		require(m.read(CLOCKS, 1) == (second == 29))
	require(m.read(CLOCKS + 0x30) == 30)


def verify(pair):
	hooks = []
	try:
		for m in pair.machines:
			hooks.append((m, m.trace_writes(CLOCKS, PERCENT - CLOCKS + 4)))
			m.cpu.ctl_flush_tb()
		check_clocks(pair)
		check_irq(pair)
	finally:
		for m, hook in hooks:
			m.cpu.hook_del(hook)
			m.cpu.ctl_flush_tb()
