"""Check the real contact sampler and stop decision with synthetic tower records."""
from itertools import product
from random import Random

from machine import require
import reports
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE

MOVE, SEGMENT = 0x20000000, 0x20000070
CONFIG, DERIVED = 0x2000a448, 0x2000a5a4
FLAGS, HIT, STABLE = 0x20002024, 0x20002080, 0x20002100
PINS = (0x4221013c, 0x42210130, 0x4221012c, 0x42220110)


def contacts(pair, geometry, switches, previous=255, enabled=63, probe=0, probing=0, home=0):
	pair.write(CONFIG+4, geometry, 1)
	pair.write(CONFIG+0xbc, probe, 1)
	pair.write(CONFIG+0x124, 1, 1)
	pair.write(0x40010808, (switches >> 7) << 11)
	pair.write(FLAGS, 64 if probing else 0, 1)
	pair.write(FLAGS+2, 64 if home else 0, 1)
	for pin in PINS:
		pair.write(pin, 0)
	# Inversion lets X- and X+ share a physical input but differ in state.
	pair.write(DERIVED, bytes((bits >> i) & 1 for bits in (switches, enabled) for i in (0, 2, 4, 1, 3, 5)))
	pair.write(STABLE, 0)
	pair.write(STABLE+4, previous)
	pair.write(STABLE+8, 0)


def record(pair, direction, motors=0xff, hit=0xffffffff):
	pair.write(SEGMENT, 0xf0f0aa00 | direction)
	pair.write(MOVE+0x10, 0x23456700 | motors)
	pair.write(MOVE+0x194, 12345)
	for i in range(3):
		pair.write(HIT + i*4, hit)


def standard(pair):
	pair.reset()
	# All six contact bits, single-axis and combined positive or negative moves.
	for geometry, direction, switches in product((0, 1, 2, 3, 8, 9, 10), (0x70, 0x77, 0x75, 0x72), range(64)):
		contacts(pair, geometry, switches)
		record(pair, direction, direction)
		stopped = pair.call("delta_endstops", SEGMENT, MOVE, 1, results=1, masked=switches & 1)
		require(pair.original.read(STABLE) == switches)
		if geometry == 3:
			mask = (2 if direction & 1 else 0) | (8 if direction & 2 else 0) | (32 if direction & 4 else 16)
			require(stopped == bool(mask & switches))

	for switches, previous, home in product(range(64), (0, 255), (0, 1)):
		contacts(pair, 3, switches, previous, home=home)
		record(pair, 0x77)
		stopped = pair.call("delta_endstops", SEGMENT, MOVE, 1, results=1)
		positive = switches & previous & 0x2a
		require(stopped == (positive == 0x2a if home else bool(positive)))
		for i, bit in enumerate((32, 2, 8)):
			require(pair.original.read(HIT+4*i) == (12345 if positive & bit else 0xffffffff))

	for geometry, direction, probe, check, source in product(
			(0, 3, 8, 9), (0, 0x40, 0x44, 0x77, 0x73), (0, 1, 2), (0, 1), (0, 16, 32, 128, 255)):
		contacts(pair, geometry, source, enabled=47 if source == 128 else 63, probe=probe, probing=1)
		record(pair, direction)
		result = pair.call("delta_endstops", SEGMENT, MOVE, check, results=1)
		if direction & 0x44 == 0x40 and probe == 1 and source & 0x90:
			require(result == 1)
			require(pair.original.read(HIT) == 12345 and pair.original.read(MOVE+0x194) == 0)
		else:
			require(pair.original.read(MOVE+0x194) == 12345)

	rng = Random(0x38e18)
	for i in range(1024):
		contacts(pair, rng.choice((0, 1, 2, 3, 8, 9, 10, 255)), rng.randrange(256),
			rng.randrange(256), rng.randrange(64), rng.randrange(3), rng.randrange(2), rng.randrange(2))
		record(pair, rng.randrange(256), rng.randrange(256), rng.choice((0, 1, 0x80000000, 0xffffffff)))
		pair.call("delta_endstops", SEGMENT, MOVE, i % 3, results=1)
	for buffered in (False, True):
		pair.reset()
		reports.configure(pair, buffered)
		pair.write(FLAGS+3, 64, 1)
		contacts(pair, 3, 63, previous=0)
		record(pair, 0x77)
		for expected in (0, 1, 0):
			require(pair.call("delta_endstops", SEGMENT, MOVE, 1, results=1) == expected)


def geometry_changes(pair):
	# Four fallback branches re-read geometry inside a branch that already
	# selected a different geometry. Force a transition only in these tests.
	for probing, direction, switches in ((1, 0x40, 16), (1, 0x77, 2), (0, 0x11, 2), (0, 0x10, 1)):
		pair.reset()
		contacts(pair, 3 if probing else 0, switches, probe=probing, probing=probing)
		record(pair, direction)
		hooks = []
		try:
			for m in pair.machines:
				def change(cpu, kind, address, size, value, count):
					count[0] += 1
					if count[0] == 1 + probing:
						cpu.mem_write(CONFIG+4, b"\x01")
				kind = UC_HOOK_MEM_READ if probing else UC_HOOK_MEM_WRITE
				addr = CONFIG+4 if probing else SEGMENT
				hooks.append((m, m.cpu.hook_add(kind, change, [0], addr, addr)))
				m.cpu.ctl_flush_tb()
			require(pair.call("delta_endstops", SEGMENT, MOVE, 1, results=1) == 1)
			require(pair.original.read(CONFIG+4, 1) == 1)
			require(pair.original.read(MOVE+0x10, 1) & 0x30 == 0)
		finally:
			for m, hook in hooks:
				m.cpu.hook_del(hook)
				m.cpu.ctl_flush_tb()


def verify(pair):
	hooks = []
	try:
		for m in pair.machines:
			for addr, size in ((MOVE, 0x198), (HIT, 12)):
				hooks.append((m, m.trace_writes(addr, size)))
			m.cpu.ctl_flush_tb()
		with pair.intercept("buffer_write"):
			standard(pair)
			geometry_changes(pair)
	finally:
		for m, hook in hooks:
			m.cpu.hook_del(hook)
			m.cpu.ctl_flush_tb()
