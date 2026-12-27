"""Check queue look-ahead, fixed junctions and atomic ownership transfers."""
from contextlib import contextmanager
from itertools import product
from random import Random
from struct import pack

from machine import require
from thermal_delta_test import CONFIG, COUNT, HEAD, slot
from thermal_remainder_test import bits
from unicorn import UC_HOOK_MEM_WRITE, arm_const as arm

TAIL = 0x20000cdc
TOOL = 0x20001324
MASK = arm.UC_ARM_REG_PRIMASK


def record(pair, index, ticks=36000, axes=0xff, flags=0, ramp=0, speed=40, vector=(20, 10, 4, 1),
		energy=1200, junction=20, entry=5, exit=5, low=4, peak=3200, acceleration=80000, steps=500):
	move = slot(index)
	pair.write(move, pack("<6I", ramp, flags, 111, 1, axes, ticks))
	pair.write(move+0x38, pack("<11f", *vector, speed, 1/max(1, speed), energy, junction, entry, exit, low))
	pair.write(move+0x17c, pack("<HH6I", 3, 5, acceleration, 8100, peak, 9, 11, steps))
	return move


def prepare(pair, head, count, geometry=3, jerk=15, z=2, e=3):
	pair.write(HEAD, head)
	pair.write(TAIL, (head+count) % 8)
	pair.write(COUNT, count)
	pair.write(CONFIG+4, geometry, 1)
	pair.write(0x200020d0, pack("<2f", jerk, z))
	pair.write(0x20001748, TOOL)
	pair.write(TOOL+0x20, bits(e))


def execute(pair, masked):
	pair.call("plan_queue", masked=masked, limit=500000)
	require(pair.original.cpu.reg_read(MASK) == 0)


@contextmanager
def handovers(pair):
	# The mask must protect the handoff even if the final flags agree.
	def write(cpu, kind, address, size, value, m):
		if (address-slot(0)) % 0x198 == 4:
			m.events.append(("blocked", address, value & 0x80, cpu.reg_read(MASK)))
	hooks = []
	try:
		for m in pair.machines:
			hooks.append((m, m.cpu.hook_add(UC_HOOK_MEM_WRITE, write, m, slot(0), slot(7)+4)))
			m.cpu.ctl_flush_tb()
		yield
	finally:
		for m, hook in hooks:
			m.cpu.hook_del(hook)
			m.cpu.ctl_flush_tb()


def ring(pair):
	for head, count, ticks, fence in product(range(8), range(8), (0, 35999, 36000, 36001), (0, 1, 2)):
		prepare(pair, head, count)
		for i in range(count+1):
			ramp = 2 if fence and i == count-fence+1 else 0
			record(pair, head+i, ticks=ticks, ramp=ramp)
		tail = slot(head+count)
		before = bytes(pair.original.cpu.mem_read(slot(head), 0x198))
		execute(pair, head & 1)
		require(pair.original.read(COUNT) == count)
		require(pair.original.read(TAIL) == (head+count) % 8)
		if count:
			require(bytes(pair.original.cpu.mem_read(slot(head), 0x198)) == before)
		require(pair.original.read(tail) & 1)
		require(not pair.original.read(tail+4) & 128)
		if count <= 2 or fence or ticks == 0:
			require(pair.original.read(tail) & 4)


def junctions(pair):
	for i, (geometry, a, b, limit, vector) in enumerate(product(
			(0, 3), (0x88, 0x77, 0x11), (0x80, 0x70, 0x11), (0, 1, 25, 100),
			((0, 0, 0, 0), (0, 0, 90, 0), (0, 0, 0, 100), (30, 40, 0, 10), (200, 200, 200, 100)))):
		prepare(pair, 6, 3, geometry, limit)
		record(pair, 7)
		last = record(pair, 8, axes=a, vector=(0, 0, 0, 0), exit=20)
		tail = record(pair, 9, axes=b, vector=vector, entry=20, speed=30)
		execute(pair, i & 1)
		if (a & 0xf0 == 0x80) != (b & 0xf0 == 0x80):
			require(pair.original.read(last+0x54) == bits(20))
			require(pair.original.read(last) & 2 and pair.original.read(tail) & 4)


def varied(pair):
	rng = Random(0x1de6c)
	for case in range(1200):
		head, count = rng.randrange(8), rng.randrange(3, 8)
		prepare(pair, head, count, rng.choice((0, 1, 3, 9)), rng.choice((0, 1, 25, 35, 500)))
		for i in range(count+1):
			vector = [rng.uniform(-100, 100) for _ in range(4)]
			record(pair, head+i, ticks=rng.choice((20000, 36000, 100000)), flags=rng.choice((0, 0, 1, 2, 16, 18)),
				ramp=rng.choice((0, 0, 1, 4, 0x12345000)), speed=rng.choice((0, 1, 10, 50, 80)),
				vector=vector, energy=rng.choice((0, 10, 100, 5000)), junction=rng.choice((0, 1, 10, 40, 90)),
				entry=rng.choice((0, 1, 5, 10, 50)), exit=rng.choice((0, 1, 10, 50, 90)),
				low=rng.choice((0, 2, 12, 35)), peak=rng.randrange(1 << 20),
				acceleration=rng.choice((0, 10000, 50000, 0x80000000)), steps=rng.randrange(10000))
		execute(pair, case & 1)


def edge_speeds(pair):
	# Vary one field at a time to preserve a valid ring and defined pointers.
	for axis, word, geometry in product(range(11), (0, 1, 0x80000000, 0xbf800000, 0x7f7fffff,
			0x7f800000, 0xff800000, 0x7fc01234, 0xff801234), (0, 3)):
		for index in (1, 2):
			prepare(pair, 6, 4, geometry, 4)
			for i in range(5):
				record(pair, 6+i, vector=(i*8, i*3, i*5, i))
			pair.write(slot(index)+0x38+4*axis, word)
			execute(pair, 1)


def verify(pair):
	pair.reset()
	for name, mask in (("queue_lock", 1), ("queue_unlock", 0)):
		for initial in (0, 1):
			pair.call(name, masked=initial)
			require(pair.original.cpu.reg_read(MASK) == mask)
	ring(pair)
	junctions(pair)
	varied(pair)
	edge_speeds(pair)
	with handovers(pair):
		ring(pair)
		junctions(pair)
