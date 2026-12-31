# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Compare the DEV-17 ARM planner with an independent, uneven 100-point bed."""
from itertools import batched, pairwise, repeat
from pathlib import Path
from struct import pack, unpack

from grid_route_test import CENTER, CLEARANCE, expected_words, nodes
from machine import require
from native_delta_test import DELTA, MACHINE, Q5, project, setup
from native_grid_cycle_test import APPROACH, MEASURE, LIFT, TRAVEL, DOWN, UP, RETURN, SETTLE, COMPLETE
from native_grid_cycle_test import ORIGIN, TOWERS, CYCLE, OUTPUT, STATE, TOP, STROKE
from native_model import Algorithms
from native_survey_test import point

FAST, XY, SLOW = 4000, 5000, 12000
# Heights are in row-major order. Include both absolute limits and the
# shortest and longest accepted second strokes. Make the two maps distinct.
FIRST = (1540, 1540, 1441, 1639, *(1460+(i*37)%161 for i in range(96)))
SECOND = (1560, 1520, 1440, 1640, *(z+(1 if i%2 else -1)*(1+i%20) for i, z in enumerate(FIRST[4:])))
OPEN, LATE, CLOSED = 0, 2, 7


def event(stage, phase, period, mask=0, positive=0, samples=OPEN):
	# samples holds the switch state at the scheduled tick, before
	# the edge and after the edge in bits 0, 1 and 2, respectively.
	return period << 16 | stage << 12 | phase << 9 | samples << 6 | positive << 3 | mask


def touch(steps, period, late):
	yield from repeat(event(MEASURE, DOWN, period, 7), steps)
	if late:
		# A last-moment closure must suppress the pending step. The
		# separate stable samples still have to arrive before reversal.
		yield event(MEASURE, DOWN, period, samples=LATE)
	yield from repeat(event(MEASURE, DOWN, period, samples=CLOSED), 3)


def lift(steps, delayed=False):
	held = steps-1 if delayed else 3
	yield from repeat(event(MEASURE, UP, FAST, 7, 7, CLOSED), held)
	yield event(MEASURE, UP, FAST, 7, 7, 3)
	yield from repeat(event(MEASURE, UP, FAST, 7, 7), steps-held-1)
	yield from repeat(event(MEASURE, UP, FAST), 3 if delayed else 1)


def measure(geometry):
	for order, (start, end) in enumerate(pairwise([CENTER, *nodes(10, 0), CENTER])):
		phase = RETURN if order == 100 else TRAVEL
		for word in expected_words(geometry, start, end):
			yield event(MEASURE, phase, XY, word & 7, (word >> 3) & 7)
		if phase == RETURN:
			yield from repeat(event(MEASURE, SETTLE, XY), 3)
			return
		_, _, index = point(10, 0, order)
		first, second = FIRST[index], SECOND[index]
		yield from touch(CLEARANCE-first, FAST, index == 0)
		yield from lift(160, delayed=index == 1)
		yield from touch(first+160-second, SLOW, index == 4)
		yield from lift(CLEARANCE-second)


def run():
	fixture = Path(__file__).with_name("native_repeat_grid_fixture.c")
	arm = Algorithms("repeat-grid-check", "grid_cycle", "grid_route", "level", "center",
		"path", "survey", "delta", extra=(fixture,), revision=17)
	geometry = setup(arm, Q5)
	arm.set(ORIGIN, pack("<3i", *TOP))
	arm.set(TOWERS, pack("<3i", *project(geometry, TOP)))
	require(arm.call("grid_arm", CYCLE, DELTA, MACHINE, limit=50000000) == 1, "Failed to arm")
	require(not arm.call("grid_start", CYCLE, ORIGIN, TOWERS), "Failed to start")

	def private():
		arm.set(STATE, bytes([0xab])*200)
		require(not arm.call("fixture_heights", CYCLE, STATE), "Published a partial map")
		require(arm.memory(STATE, 200) == bytes([0xab])*200, "Partial heights written")

	def play(events):
		clock = ticks = edges = 0
		for batch in batched(events, 1024):
			private()
			arm.set(OUTPUT, pack(f"<{len(batch)}I", *batch))
			n = arm.call("fixture_replay", CYCLE, OUTPUT, len(batch), STATE, limit=3000000)
			error, = unpack("<I", arm.memory(STATE, 4))
			require(not error and n == len(batch), "Group", ticks+n, arm.m.string(error) if error else "Short batch")
			ticks += n
			edges += sum(bool(word & 7) for word in batch)
			clock += sum(word >> 16 for word in batch)
		return clock, ticks, edges

	a = play(repeat(event(APPROACH, TRAVEL, FAST, 7), STROKE))
	b = play(measure(geometry))
	c = play(repeat(event(LIFT, COMPLETE, FAST, 7, 7), STROKE))
	require(arm.call("fixture_heights", CYCLE, STATE) == 1, "Missing final map")
	heights = tuple(z+1480 for z in unpack("<100h", arm.memory(STATE, 200)))
	require(heights == SECOND and heights != FIRST, "Wrong contact or point order")
	micros, ticks, edges = (sum(row) for row in zip(a, b, c))
	require(edges == 149898+2*STROKE+2*sum(2040-z for z in SECOND), edges)
	require(ticks == edges+803+4, ticks, edges)
	require(micros < 1920000000, micros)
	print("PASS all 100 slow heights and step groups,", edges, "groups,", ticks, "ticks,", micros, "scheduled us")


if __name__ == "__main__":
	run()
