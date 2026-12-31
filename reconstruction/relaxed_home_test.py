# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Exercise DEV-20 homing and profile gates without a printer."""
from argparse import ArgumentParser
from pathlib import Path
from struct import pack, unpack

from machine import Machine, SRAM, require
from native_delta_test import DELTA, MACHINE, Q5, TOWER, machine, project, setup
from native_model import Algorithms
from usb_f103 import PREFIX, SLOTS, unpack_slot

HOME, CENTER, ORIGIN, MASK, CYCLE = (SRAM+n for n in (0x900, 0xa00, 0xa40, 0xa60, 0x2000))
CHECK, SEEK, BACK, REPEAT, ALIGN, _, FAILED = range(1, 8)
RANGE, UNSTABLE, RELEASE, TIME = 4, 5, 6, 8
FIRST_LIMIT, TOP, CLEARANCE = 17642, 16682, 1880
# Word offsets of the unsigned fields in Q5Home for DEV-19 and DEV-20.
FAULT, STEP, DELAY, MOVED, TRIM, CAPS, AGE, STABLE = 1, 2, 4, 7, 10, 18, 24, 30


class LinkedSlot(Algorithms):
	def __init__(self, path):
		raw, self.entries = unpack_slot(path.read_bytes(), "A")
		address = SLOTS["A"]+PREFIX
		page = address & ~4095
		self.m = Machine({page: bytes(address-page)+raw}, {})


def get(arm, word, count=1):
	values = unpack(f"<{count}I", arm.memory(HOME+4*word, 4*count))
	return values if count > 1 else values[0]


def put(arm, word, *values):
	arm.set(HOME+4*word, pack(f"<{len(values)}I", *values))


def begin(arm, config=Q5):
	geometry = setup(arm, config)
	require(arm.call("home_begin", HOME, DELTA, MACHINE, FIRST_LIMIT) == 1, config)
	return geometry


def tick(arm, inputs=0, elapsed=None):
	return arm.call("home_tick", HOME, inputs, get(arm, DELAY) if elapsed is None else elapsed)


def enter_seek(arm, *, delay=5000):
	for phase in (CHECK, CHECK, SEEK):
		require(tick(arm) == phase and get(arm, STEP) == 0)
	put(arm, DELAY, delay)


def profiles(arm, revision):
	checks = ((Q5["offset"], True), ((0, 40, 13), True), ((39, 20, 0), True),
		((0, 0, 0), True), ((0, 41, 12), False))
	for trims, in_range in checks:
		begin(arm, dict(Q5, offset=trims))
		qualified = trims == Q5["offset"] or revision >= 20 and in_range
		require(bool(arm.call("grid_home", HOME, DELTA, MACHINE)) == qualified, revision, trims)
		arm.call("center_setup", CENTER, DELTA, MACHINE)
		require(bool(unpack("<I", arm.memory(CENTER, 4))[0]) == qualified, revision, trims)
		expected = tuple(base+trim for base, trim in zip((25343, 25343, 25346, 11589, 11589, 11592), trims*2))
		require(get(arm, CAPS, 6) == (expected if qualified else (0,)*6), revision, trims)
		require(bool(arm.call("grid_arm", CYCLE, DELTA, MACHINE, limit=50_000_000)) == (trims == Q5["offset"]))
	if revision < 20:
		return

	# Rejection must remove a previously valid extension, including on a
	# failure after the first two tower calculations passed.
	for address, value in ((DELTA+4*11, 32321), (HOME+4*(TRIM+2), 1), (HOME+4*5, FIRST_LIMIT-1),
			(MACHINE+4*11, 106901)):
		begin(arm)
		require(arm.call("grid_home", HOME, DELTA, MACHINE) == 1)
		arm.set(address, pack("<I", value))
		require(arm.call("grid_home", HOME, DELTA, MACHINE) == 0 and get(arm, CAPS, 6) == (0,)*6, address)
	for config in (dict(Q5, probe=(0, 0, 18000)), dict(Q5, length=(105000, 105000, 218530))):
		begin(arm, config)
		arm.call("center_setup", CENTER, DELTA, MACHINE)
		require(arm.memory(CENTER, 4) == bytes(4), config)
	begin(arm)
	arm.set(MACHINE, machine(dict(Q5, offset=(1, 2, 3))))
	arm.set(DELTA+4*12, pack("<3i", 1, 2, 3))
	require(arm.call("grid_home", HOME, DELTA, MACHINE) == 0 and get(arm, CAPS, 6) == (0,)*6)
	arm.call("center_setup", CENTER, DELTA, MACHINE)
	require(arm.memory(CENTER, 4) == bytes(4))


def confirmation(arm, revision):
	budget = 16 if revision >= 20 else 8
	for stable_on_last in (False, True):
		begin(arm)
		enter_seek(arm)
		require(tick(arm) == SEEK and get(arm, STEP) == 7)
		for sample in range(1, budget+1):
			final_three = stable_on_last and sample > budget-3
			closed = 1 if final_three or sample % 2 and sample < budget-3 else 0
			require(tick(arm, closed) == SEEK and get(arm, STEP) == 6, revision, sample)
			require(get(arm, MOVED) == 1 and get(arm, AGE) == sample, revision, sample)
			require(get(arm, STABLE) == (sample == budget and stable_on_last), revision, sample)
		require(tick(arm) == FAILED and get(arm, FAULT) == UNSTABLE and get(arm, STEP) == 0)

	# A pressed switch after the full release stroke still stops the move.
	begin(arm)
	put(arm, 0, BACK)
	put(arm, MOVED, 160, 159, 159)
	require(tick(arm, 1) == FAILED and get(arm, FAULT) == RELEASE and get(arm, STEP) == 0)

	# Probe uses its own unchanged eight-observation budget.
	arm.call("probe_begin", CENTER, CLEARANCE)
	arm.set(CENTER+4*3, pack("<I", CLEARANCE-1540))
	for sample in range(1, 10):
		require(arm.call("probe_tick", CENTER, 8 if sample % 2 else 0, MASK) == (0 if sample <= 8 else 5))
		require(arm.memory(MASK, 4) == bytes(4), sample)


def limits(arm):
	trims = (0, 40, 13)
	for reference, confirmed in ((7000, False), (7000, True), (FIRST_LIMIT, True)):
		begin(arm, dict(Q5, offset=trims))
		require(arm.call("grid_home", HOME, DELTA, MACHINE) == 1)
		enter_seek(arm)
		if not confirmed:
			put(arm, MOVED, reference, FIRST_LIMIT, 1)
			require(tick(arm, 1) == FAILED and get(arm, FAULT) == RANGE and get(arm, STEP) == 0)
			continue
		put(arm, STABLE, 1)
		cap = min(25343+trims[1], reference+11589+trims[1])
		put(arm, MOVED, reference, cap-1, 1)
		require(tick(arm, 1) == SEEK and get(arm, STEP) == 6 and get(arm, MOVED+1) == cap, cap)
		require(tick(arm, 1) == FAILED and get(arm, FAULT) == RANGE and get(arm, STEP) == 0, cap)


def timing(arm, revision):
	home_slack = 2500 if revision >= 20 else 625
	for late in (-1, 0, home_slack, home_slack+1):
		begin(arm)
		enter_seek(arm, delay=625)
		accepted = 0 <= late <= home_slack
		require(tick(arm, elapsed=625+late) == (SEEK if accepted else FAILED), late)
		require(get(arm, STEP) == (7 if accepted else 0) and get(arm, FAULT) == (0 if accepted else TIME), late)

	geometry = begin(arm)
	require(arm.call("grid_arm", CYCLE, DELTA, MACHINE, limit=50_000_000) == 1)
	arm.set(ORIGIN, pack("<3i", 0, 0, TOP))
	arm.set(TOWER, pack("<3i", *project(geometry, (0, 0, TOP))))
	require(arm.call("grid_start", CYCLE, ORIGIN, TOWER) == 0)
	grid_slack = 2500 if revision >= 20 else 1000

	def boundaries():
		period = arm.call("grid_period", CYCLE)
		for late in (-1, grid_slack+1):
			error = arm.call("grid_tick", CYCLE, 0, period+late)
			require(error and arm.m.string(error) == b"GRID TIME", revision, period, late)
		require(arm.call("grid_tick", CYCLE, 0, period+grid_slack) == 0, revision, period)

	boundaries()
	for _ in range(TOP-CLEARANCE-1):
		require(arm.call("grid_sent", CYCLE) == 0)
		period = arm.call("grid_period", CYCLE)
		require(period >= 625 and arm.call("grid_tick", CYCLE, 0, period) == 0)
	require(arm.call("grid_sent", CYCLE) == 0)
	boundaries()


def verify(arm, revision, label):
	profiles(arm, revision)
	confirmation(arm, revision)
	timing(arm, revision)
	if revision >= 20:
		limits(arm)
	print(f"PASS {label}: center/grid profiles, bounce, release, seek limits and timing")


def run(elf=None, *, revision=20):
	if elf:
		verify(LinkedSlot(elf), revision, f"linked DEV-{revision} A")
		return
	units = "homing", "center", "grid_cycle", "grid_route", "level", "path", "survey", "delta"
	for rev in (19, revision):
		arm = Algorithms(f"relaxed-home-{rev}", *units, revision=rev)
		verify(arm, rev, f"standalone DEV-{rev}")


if __name__ == "__main__":
	parser = ArgumentParser(description=__doc__)
	parser.add_argument("--elf", type=Path, help="test an existing linked DEV-20 slot A ELF")
	run(parser.parse_args().elf)
