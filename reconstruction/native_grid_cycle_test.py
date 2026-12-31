# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Run the private grid cycle on ARM with independent carriage feedback."""
from itertools import batched, pairwise, repeat
from pathlib import Path
from struct import pack, unpack
from typing import NamedTuple
from unittest.mock import patch

from grid_route_test import CENTER, CLEARANCE, PERIOD, expected_words, nodes
from machine import SRAM, require
from native_delta_test import DELTA, MACHINE, Q5, project, setup
import native_model
from native_survey_test import point

IDLE, APPROACH, MEASURE, LIFT, PARKED = range(5)
TRAVEL, DOWN, UP, RETURN, SETTLE, COMPLETE = range(2, 8)
TOP = (0, 0, 16682)
STROKE = TOP[2] - CLEARANCE
NOMINAL, LOW = 1480, 1440
GRID_XY = 84623
HEIGHTS = (0, -40, 160, *((i * 47) % 201 - 40 for i in range(3, 25)))
Z_GROUPS = sum(CLEARANCE - NOMINAL - height for height in HEIGHTS)
MEASURE_EVENTS = GRID_XY + 2 * Z_GROUPS + 25 * 4 + 3
ORIGIN, TOWERS, RIG, CYCLE, OUTPUT, STATE = (SRAM + offset for offset in
	(0x800, 0x810, 0x1000, 0x2000, 0xa000, 0xb100))
RIG_FLAGS = RIG + 78 * 4
BATCH = 1024


class State(NamedTuple):
	requested: int
	stage: int
	phase: int
	mask: int
	positive: int
	points: int
	approach: int
	xy: int
	down: int
	up: int
	lift: int
	draft_ready: int
	x: int
	y: int
	z: int


def trace(stage, phase, mask=0, positive=0):
	return (stage << 12) | (phase << 8) | (positive << 3) | mask


def samples(geometry, late=False):
	for order, (start, end) in enumerate(pairwise([CENTER, *nodes(5, 0), CENTER])):
		phase = RETURN if order == 25 else TRAVEL
		for word in expected_words(geometry, start, end):
			yield trace(MEASURE, phase) | (word & 63)
		if phase == RETURN:
			yield from repeat(trace(MEASURE, SETTLE), 3)
			break
		_, _, index = point(5, 0, order)
		distance = CLEARANCE - NOMINAL - HEIGHTS[index]
		yield from repeat(trace(MEASURE, DOWN, 7), distance)
		yield from repeat(trace(MEASURE, DOWN), 3 + (late and not order))
		yield from repeat(trace(MEASURE, UP, 7, 7), distance)
		yield trace(MEASURE, UP)


class Cycle:
	def __init__(self, arm, *, start=True, late=False, heights=HEIGHTS):
		self.arm = arm
		self.halted = False
		self.geometry = setup(arm, Q5)
		self.top = project(self.geometry, TOP)
		contacts = []
		for order in range(25):
			x, y, index = point(5, 0, order)
			contacts.extend(project(self.geometry, (x, y, NOMINAL + heights[index])))
		arm.set(RIG, pack("<78i4I", *self.top, *contacts, late, 0, 0, 0))
		self.origin(TOP, self.top)
		require(arm.call("grid_arm", CYCLE, DELTA, MACHINE, limit=50000000) == 1, "Grid did not arm")
		if start:
			self.ok("start", ORIGIN, TOWERS)

	def origin(self, origin, tower):
		self.arm.set(ORIGIN, pack("<3i", *origin))
		self.arm.set(TOWERS, pack("<3i", *tower))

	def state(self):
		self.arm.call("fixture_cycle_state", CYCLE, STATE)
		return State(*unpack("<15i", self.arm.memory(STATE, 60)))

	def private(self):
		require(self.arm.call("grid_complete", CYCLE) == 0, "A partial result became complete")
		guard = b"\xcc" * 50
		self.arm.set(STATE, guard)
		require(self.arm.call("fixture_cycle_map", CYCLE, STATE) == 0, "A partial map escaped")
		require(self.arm.memory(STATE, len(guard)) == guard, "Partial publication changed output")

	def ok(self, operation, *args):
		require(not self.halted)
		error = self.arm.call("grid_" + operation, CYCLE, *args)
		require(not error, operation, self.arm.m.string(error) if error else b"")

	def reject(self, operation, expected, *args):
		require(not self.halted)
		pointer = self.arm.call("grid_" + operation, CYCLE, *args)
		self.halted = True
		require(pointer and self.arm.m.string(pointer) == expected.encode(), operation, expected, self.state())
		self.private()

	def read(self, groups, error=None):
		require(not self.halted)
		count = self.arm.call("fixture_cycle_read", CYCLE, RIG, OUTPUT, groups, limit=2000000)
		pointer, = unpack("<I", self.arm.memory(RIG_FLAGS + 12, 4))
		if error:
			self.halted = True
			require(count == 0 and pointer and self.arm.m.string(pointer) == error.encode(), error, self.state())
			self.private()
		else:
			require(not pointer and count == groups, count, groups, self.arm.m.string(pointer) if pointer else self.state())

	def skip(self, count):
		while count:
			groups = min(BATCH, count)
			self.read(groups)
			count -= groups

	def compare(self, expected):
		for batch in batched(expected, BATCH):
			self.read(len(batch))
			actual = unpack(f"<{len(batch)}I", self.arm.memory(OUTPUT, 4 * len(batch)))
			if actual != batch:
				for group, (got, desired) in enumerate(zip(actual, batch)):
					require(got == desired, "Group mismatch", group, hex(got), hex(desired))

	def emit_pending(self):
		state = self.state()
		require(state.mask)
		current = unpack("<3i", self.arm.memory(RIG, 12))
		tower = tuple(position + ((1 if state.positive & (1 << axis) else -1) if state.mask & (1 << axis) else 0)
			for axis, position in enumerate(current))
		self.arm.set(RIG, pack("<3i", *tower))


def completed(arm):
	cycle = Cycle(arm, late=True)
	cycle.private()
	cycle.compare(repeat(trace(APPROACH, TRAVEL, 7), STROKE))
	state = cycle.state()
	require(state.stage == MEASURE and state.approach == STROKE and not state.xy and state[-3:] == project(cycle.geometry, CENTER), state)
	cycle.compare(samples(cycle.geometry, late=True))
	state = cycle.state()
	require(state.stage == LIFT and state.draft_ready and state.points == 25, state)
	require(state[-3:] == project(cycle.geometry, CENTER), state)
	cycle.private()
	cycle.compare(repeat(trace(LIFT, COMPLETE, 7, 7), STROKE))
	state = cycle.state()
	require(state.stage == PARKED and not state.mask and state[-3:] == cycle.top, state)
	require(state[6:11] == (STROKE, GRID_XY, Z_GROUPS, Z_GROUPS, STROKE), state)
	require(unpack("<2I", arm.memory(RIG_FLAGS, 8)) == (0, 1), "Late contact did not suppress exactly one pulse")
	require(arm.call("grid_complete", CYCLE) == 1)
	require(arm.call("fixture_cycle_map", CYCLE, STATE) == 1)
	require(unpack("<25h", arm.memory(STATE, 50)) == HEIGHTS)
	print(f"PASS nonflat grid and TOP return: {STROKE} approach, {GRID_XY} XY, "
		f"{Z_GROUPS} down and up, {STROKE} lift, one late suppression", flush=True)
	setup(arm, dict(Q5, probe=(0, 0, 18501)))
	require(arm.call("grid_arm", CYCLE, DELTA, MACHINE, limit=50000000) == 0)
	require(cycle.state()[:2] == (0, IDLE))
	cycle.private()
	print("PASS rejected rearm invalidates the previously ready private result", flush=True)


def origins_and_acknowledgment(arm):
	for origin in ((1, 0, TOP[2]), (0, 1, TOP[2]), CENTER, (0, 0, TOP[2] + 1)):
		cycle = Cycle(arm, start=False)
		cycle.origin(origin, cycle.top)
		cycle.reject("start", "GRID ORIGIN", ORIGIN, TOWERS)
	cycle = Cycle(arm, start=False)
	cycle.origin(TOP, (cycle.top[0] - 1, *cycle.top[1:]))
	cycle.reject("start", "GRID TOWERS", ORIGIN, TOWERS)

	cycle = Cycle(arm)
	cycle.ok("tick", 0, PERIOD)
	cycle.ok("recheck", 0)
	require(cycle.state().mask == 7 and not cycle.state().approach)
	cycle.reject("tick", "GRID PENDING", 0, PERIOD)
	require(not cycle.state().approach)

	cycle = Cycle(arm)
	cycle.skip(1)
	cycle.reject("sent", "GRID NO STEP")
	require(cycle.state().approach == 1)

	cycle = Cycle(arm)
	cycle.reject("tick", "GRID TIME", 0, PERIOD + 1001)
	require(not cycle.state().approach)

	cycle = Cycle(arm)
	cycle.skip(STROKE - 1)
	arm.call("fixture_cycle_skew", CYCLE)
	cycle.ok("tick", 0, PERIOD)
	cycle.ok("recheck", 0)
	cycle.emit_pending()
	cycle.reject("sent", "GRID ENTRY")
	require(cycle.state().stage == APPROACH)
	print("PASS wrong origin, wrong tower coordinates, missing and extra acknowledgment, and wrong clearance handoff", flush=True)


def input_and_final_lift(arm):
	cycle = Cycle(arm)
	cycle.skip(STROKE)
	cycle.ok("tick", 0, PERIOD)
	cycle.reject("recheck", "GRID INPUT", 4)
	require(cycle.state().xy == 0 and cycle.state()[-3:] == project(cycle.geometry, CENTER))

	cycle = Cycle(arm)
	cycle.skip(STROKE)
	arm.set(RIG_FLAGS + 8, pack("<I", 7))
	cycle.read(1, "FIXTURE DIRECTION")
	require(cycle.state().xy == 0 and cycle.state()[-3:] == project(cycle.geometry, CENTER))

	cycle = Cycle(arm)
	first_groups = sum(1 for _ in expected_words(cycle.geometry, CENTER, next(nodes(5, 0))))
	cycle.skip(STROKE + first_groups - 1)
	cycle.ok("tick", 0, PERIOD)
	require(cycle.state().phase == DOWN and cycle.state().xy == first_groups - 1)
	cycle.reject("recheck", "GRID INPUT", 8)

	cycle = Cycle(arm, heights=(LOW - NOMINAL, *HEIGHTS[1:]))
	cycle.skip(STROKE + first_groups + CLEARANCE - LOW)
	require(cycle.state().down == CLEARANCE - LOW)
	cycle.reject("tick", "GRID MISS", 0, PERIOD)

	for operation, inputs in (("poll", 16), ("recheck", 4)):
		cycle = Cycle(arm)
		cycle.skip(STROKE + MEASURE_EVENTS + STROKE - 1)
		require(cycle.state().draft_ready and cycle.state().lift == STROKE - 1)
		if operation == "recheck":
			cycle.ok("tick", 0, PERIOD)
		cycle.reject(operation, "GRID INPUT", inputs)
		require(cycle.state().lift == STROKE - 1)

	cycle = Cycle(arm)
	cycle.skip(STROKE + MEASURE_EVENTS + STROKE - 1)
	arm.call("fixture_cycle_skew", CYCLE)
	cycle.ok("tick", 0, PERIOD)
	cycle.ok("recheck", 0)
	cycle.emit_pending()
	cycle.reject("sent", "GRID PARK")
	require(cycle.state().stage == LIFT)
	print("PASS tower input, direction guard, late lateral contact, probe floor, final lift stop and park mismatch", flush=True)


def run():
	fixture = Path(__file__).with_name("native_grid_cycle_fixture.c")
	with patch.object(native_model, "OUT", Path("build")):
		arm = native_model.Algorithms("grid-cycle-check", "grid_cycle", "grid_route", "level", "path", "survey", "delta",
			extra=(fixture,), revision=16)
	size = arm.call("fixture_cycle_size")
	require(0 < size < OUTPUT - CYCLE - 16, size)
	guard = b"grid-cycle-guard"
	bounds = (CYCLE - len(guard), CYCLE + size, OUTPUT - len(guard), OUTPUT + 4 * BATCH)
	for address in bounds:
		arm.set(address, guard)
	completed(arm)
	origins_and_acknowledgment(arm)
	input_and_final_lift(arm)
	require(all(arm.memory(address, len(guard)) == guard for address in bounds), "Scratch guard changed")


if __name__ == "__main__":
	run()
