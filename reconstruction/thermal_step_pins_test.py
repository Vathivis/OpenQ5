"""Check a Z adjustment with synthetic GPIO levels and signed pending steps."""
from itertools import product
from random import Random

from machine import require, SP
from unicorn import UC_HOOK_MEM_WRITE, arm_const as arm

CONFIG, FLAGS, PENDING = 0x2000a448, 0x20002024, 0x2000202e
STEP = (0x4223018c, 0x42230180, 0x42218194)
DIR = ((0x40011800, 4), (0x40010c00, 512), (0x40010c00, 16))


def inputs(pair, bits):
	pair.write(0x40011808, 4 if bits & 1 else 0)
	pair.write(0x40010c08, (512 if bits & 2 else 0) | (16 if bits & 4 else 0))


def delay_counts(pair):
	# A complete five-to-zero countdown has seven stores in one stack slot.
	for width in (0xfffffffd, 0xfffffffe, 0xffffffff, 0, 1, 25):
		pair.reset()
		pair.write(CONFIG+0xf4, width)
		pair.write(PENDING, 1, 2)
		logs = [{}, {}]
		hooks = []
		try:
			for m, log in zip(pair.machines, logs):
				def observe(cpu, kind, address, size, value, data):
					data.setdefault(address, []).append(value & 0xffffffff)
				hooks.append((m, m.cpu.hook_add(UC_HOOK_MEM_WRITE, observe, log, SP-1024, SP-1)))
				m.cpu.ctl_flush_tb()
			pair.call("babystep")
			for log in logs:
				n = 0
				for values in log.values():
					n += sum(values[i:i+7] == [5, 4, 3, 2, 1, 0, 0xffffffff] for i in range(len(values)))
				require(n == 20 + (0 if width == 0xfffffffd else ((width+2) & 0xffffffff)), width, n)
		finally:
			for m, hook in hooks:
				m.cpu.hook_del(hook)
				m.cpu.ctl_flush_tb()


def verify(pair):
	rng = Random(0x188d0)
	for masked in (0, 1):
		pair.reset()
		pair.call("disable_interrupts", masked=masked)
		require(pair.original.cpu.reg_read(arm.UC_ARM_REG_PRIMASK) == 1)
	delay_counts(pair)
	for i, (mode, pending, bits, invert) in enumerate(product(
			(0, 3, 8), (-32768, -1, 0, 1, 2, 32767), range(8), range(8))):
		pair.reset(rng.randbytes(65536))
		pair.write(CONFIG+4, mode, 1)
		pair.write(PENDING, pending & 0xffff, 2)
		pair.write(CONFIG+0xf4, (0xfffffffd, 0xfffffffe, 0xffffffff, 0, 1, 8)[i % 6])
		pair.write(FLAGS, i & 255, 1)
		for axis in range(3):
			pair.write(CONFIG+0x76+axis, (invert >> axis) & 1, 1)
			pair.write(CONFIG+0xf9+axis, (i >> axis) & 1, 1)
			pair.write(CONFIG+0x121+axis, ((bits ^ invert ^ (7 if pending > 0 else 0)) >> axis) & 1, 1)
		inputs(pair, bits)
		pair.call("babystep", masked=i & 1)
		m = pair.original
		require(m.read(PENDING, 2) == ((pending + (1 if pending <= 0 else -1)) & 0xffff))
		require(m.read(FLAGS, 1) == i & 254)
		axes = range(0 if mode == 3 else 2, 3)
		levels = [("write", STEP[a], 4, 1) for a in axes] + [("write", p, 4, 0) for p in STEP]
		require([e for e in m.events if e[1] in STEP] == levels)
		restored = [("write", DIR[a][0] + (0x10 if bits & (1 << a) else 0x14), 4, DIR[a][1]) for a in axes]
		require(m.events[-len(axes):] == restored)
	for pending, level in product((1, -1), (2, 127, 128, 255)):
		pair.reset()
		pair.write(CONFIG+4, 3, 1)
		pair.write(CONFIG+0x76, bytes([level]*3))
		pair.write(CONFIG+0x121, bytes([1]*3))
		pair.write(PENDING, pending & 0xffff, 2)
		inputs(pair, 7)
		pair.call("babystep")
