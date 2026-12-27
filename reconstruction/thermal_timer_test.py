"""Check timer setup, IRQ priorities and transfer into the PWM/ADC service."""
from itertools import product
from random import Random
from struct import pack

from machine import require
import thermal_control_test as tc

TIMERS = {
	2: (0x40000000, 7199, 4, 28),
	4: (0x40000800, 100, 208, 30),
	5: (0x40000c00, 7199, 39, 50)
}


def check(m, n):
	base, divider, period, irq = TIMERS[n]
	writes = [e for e in m.events if e[0] == "write"]
	require(("write", base+0x28, 2, divider) in writes)
	require(("write", base+0x2c, 2, period) in writes)
	require(("write", base+0x10, 2, 0xfffe) in writes)
	require(("write", 0xe000e100 + 4*(irq >> 5), 4, 1 << (irq & 31)) in writes)
	require(m.read(base, 2) & 1 and m.read(base+0xc, 2) & 1)


def verify(pair):
	rng = Random(0x2a24c)
	for group, masked, seed in product(range(8), (0, 1), (0, 0xffff, 0x4730)):
		pair.reset(rng.randbytes(65536))
		pair.write(0xe000ed0c, group << 8)
		pair.write(0x4002101c, seed)
		pair.call("timer_setup_hook", masked=masked)
		require(not pair.original.events)
		for n, (base, *_) in TIMERS.items():
			pair.write(base, seed, 2)
			pair.write(base+0xc, seed, 2)
			pair.write(base+0x10, seed, 2)
			pair.call(f"init_tim{n}", masked=masked)
			check(pair.original, n)
		pair.call("init_timers", masked=masked)
		for n in TIMERS:
			check(pair.original, n)
		irq_enables = [e[3] for e in pair.original.events if e[1] in (0xe000e100, 0xe000e104)]
		require(irq_enables == [1 << 28, 1 << 30, 1 << 18])

	# Supply update events at the TIM4 register boundary. Run the actual
	# IRQ, sampling, conversion and control code in both machines.
	tc.setup(pair, 1, 1)
	pair.write(tc.DERIVED + 0x14, 2, 1)
	pair.write(tc.DERIVED + 0x31, 3, 1)
	pair.write(tc.FIRST+1, 1, 1)
	pair.write(tc.BED+1, 1, 1)
	pair.write(0x2000ce30, pack("<4H", 3900, 1, 3800, 2))
	pair.call("init_timers")
	for _ in range(64):
		pair.write(0x40000810, 1, 2)
		pair.call("tim4_irq")
		require(("write", 0x40000810, 2, 0xfffe) in pair.original.events)
	pair.call("manage_heaters")
	require(pair.original.read(tc.DUTY, 2) == 0xeded)
