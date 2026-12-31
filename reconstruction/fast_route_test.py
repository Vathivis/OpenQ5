# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Check fast Cartesian and carriage rates, grid handoffs and switch guards offline."""
from itertools import batched, pairwise, repeat
from math import isqrt
from pathlib import Path
from struct import pack, unpack

from grid_route_test import CENTER, CLEARANCE, LINE, ROUTE, nodes
from machine import require
from native_delta_test import DELTA, MACHINE, project, setup
from native_grid_cycle_test import APPROACH, MEASURE, LIFT, TRAVEL, DOWN, UP, RETURN, SETTLE, COMPLETE
from native_grid_cycle_test import ORIGIN, TOWERS, CYCLE, OUTPUT, STATE, TOP, STROKE
from native_model import Algorithms
from native_path_test import reference
from native_repeat_grid_test import FIRST, SECOND, CLOSED, LATE, event
from native_survey_test import point

SPEED_MM_S, SLOW, ACCELERATION = 20, 12000, 300
FAST, FEED = 1_000_000 // (80 * SPEED_MM_S), 60 * SPEED_MM_S
CONFIRM = 4000


def ramp(sent, length=0):
	def velocity(at):
		distance = min(at, length-at) if length else at
		return min(80*SPEED_MM_S, isqrt(2*ACCELERATION*80*distance))

	speed = velocity(sent)+velocity(sent+1)
	return (2_000_000+speed-1)//speed


def segments(geometry, start, end):
	for x, y, z, duration in reference(geometry, start, end, FEED, ACCELERATION, 0):
		change = x, y, z
		groups = max(map(abs, change))
		require(groups > 0)
		yield change, groups, duration, max(duration, groups * FAST)


def stats(geometry, start, end):
	rows = list(segments(geometry, start, end))
	return (len(rows), sum(n for _, n, _, _ in rows), min(t // n for _, n, _, t in rows),
		max((t + n - 1) // n for _, n, _, t in rows), sum(t for _, _, _, t in rows),
		sum(t != raw for _, _, raw, t in rows), sum(n for _, n, raw, t in rows if t != raw))


def travel(geometry, start, end, phase=TRAVEL):
	for change, count, _, duration in segments(geometry, start, end):
		positive = sum(1 << i for i, d in enumerate(change) if d > 0)
		for group in range(1, count + 1):
			mask = sum(1 << i for i, d in enumerate(map(abs, change))
				if (group*d + count//2)//count != ((group-1)*d + count//2)//count)
			delay = group*duration//count - (group-1)*duration//count
			yield event(MEASURE, phase, delay, mask, positive)


def lift(distance):
	for sent in range(distance):
		yield event(MEASURE, UP, ramp(sent, distance), 7, 7, CLOSED if sent < 3 else 0)
	yield event(MEASURE, UP, CONFIRM)


def touch(distance, slow=False, late=False):
	for sent in range(distance):
		yield event(MEASURE, DOWN, SLOW if slow else ramp(sent), 7)
	period = SLOW if slow else ramp(distance)
	if late:
		yield event(MEASURE, DOWN, period, samples=LATE)
	yield event(MEASURE, DOWN, period, samples=CLOSED)
	yield from repeat(event(MEASURE, DOWN, SLOW if slow else CONFIRM, samples=CLOSED), 2)


def check_cycle(arm, geometry, points, *, slack=1000):
	arm.set(ORIGIN, pack("<3i", *TOP))
	arm.set(TOWERS, pack("<3i", *project(geometry, TOP)))
	require(arm.call("grid_arm", CYCLE, DELTA, MACHINE, limit=50000000) == 1)
	require(not arm.call("grid_start", CYCLE, ORIGIN, TOWERS))
	micros = ticks = edges = 0

	def play(events, fault=None):
		nonlocal micros, ticks, edges
		for batch in batched(events, 1024):
			arm.set(OUTPUT, pack(f"<{len(batch)}I", *batch))
			n = arm.call("fixture_replay", CYCLE, OUTPUT, len(batch), STATE, limit=3000000)
			error, = unpack("<I", arm.memory(STATE, 4))
			if fault:
				require(n == len(batch)-1 and error and arm.m.string(error) == fault, n, fault)
			else:
				require(n == len(batch) and not error, n, arm.m.string(error) if error else "Incomplete replay")
				micros += sum(word >> 16 for word in batch)
				edges += sum(bool(word & 7) for word in batch)
				ticks += n

	transfer = [ramp(sent, STROKE) for sent in range(STROKE)]
	require((transfer[0], min(transfer), transfer[-1]) == (9133, FAST, 9133))
	for delta in (-1, slack+1):
		error = arm.call("grid_tick", CYCLE, 0, transfer[0] + delta)
		require(error and arm.m.string(error) == b"GRID TIME", delta)
	play(event(APPROACH, TRAVEL, delay, 7) for delay in transfer)
	first_leg = list(travel(geometry, CENTER, points[1]))
	play(first_leg[:-1])

	# The last lateral pulse still checks its lateral inputs after the
	# planner selected descent and the fast period for the next event.
	size = arm.call("fixture_fast_cycle_size")
	snapshot = arm.memory(CYCLE, size)
	require(not arm.call("grid_tick", CYCLE, 0, (first_leg[-1] >> 16) + slack))
	error = arm.call("grid_recheck", CYCLE, 8)
	require(error and arm.m.string(error) == b"GRID INPUT")
	arm.set(CYCLE, snapshot)
	play(first_leg[-1:])

	# A short contact between the tick and edge stops the descent
	# until a stable contact arrives or the observation limit expires.
	first_distance = CLEARANCE-1540
	descent = list(touch(first_distance, late=True))
	play(descent[:-3])
	snapshot = arm.memory(CYCLE, size)
	bounce = [event(MEASURE, DOWN, ramp(first_distance)), *repeat(event(MEASURE, DOWN, CONFIRM), 8)]
	play(bounce, b"GRID BOUNCE")
	arm.set(CYCLE, snapshot)
	play(descent[-3:])

	# Permit release between the last rising edge and the next poll.
	# A switch still closed after that edge must fail at exactly 2 mm.
	play(event(MEASURE, UP, ramp(sent, 160), 7, 7, CLOSED) for sent in range(159))
	snapshot = arm.memory(CYCLE, size)
	last_lift = ramp(159, 160)
	play([event(MEASURE, UP, last_lift, 7, 7, CLOSED)], b"GRID STUCK")
	arm.set(CYCLE, snapshot)
	play([event(MEASURE, UP, last_lift, 7, 7, 3)])
	play(repeat(event(MEASURE, UP, CONFIRM), 3))

	snapshot = arm.memory(CYCLE, size)
	for distance, inputs in ((139, CLOSED), (180, 0)):
		probe = [*repeat(event(MEASURE, DOWN, SLOW, 7), distance), event(MEASURE, DOWN, SLOW, samples=inputs)]
		play(probe, b"GRID REPEAT")
		arm.set(CYCLE, snapshot)

	play(touch(1540+160-1520, slow=True))
	play(lift(CLEARANCE-1520))
	require(arm.call("fixture_fast_point", CYCLE, 0, CLEARANCE+160-1520, 1520) == 1)
	require(arm.call("grid_period", CYCLE) == next(travel(geometry, points[1], points[2])) >> 16)
	print(f"PASS vertical transfer {transfer[0]}–{min(transfer)}–{transfer[-1]} us, {sum(transfer)} us total; "
		"last XY edge, bounce, 160-step release, early and late repeat faults and draft measurement")

	for order in range(1, 100):
		play(travel(geometry, points[order], points[order+1]))
		_, _, index = point(10, 0, order)
		first, second = FIRST[index], SECOND[index]
		play(touch(CLEARANCE-first))
		play(lift(160))
		play(touch(first+160-second, slow=True, late=index == 4))
		play(lift(CLEARANCE-second))
	play(travel(geometry, points[-2], points[-1], RETURN))
	play(repeat(event(MEASURE, SETTLE, 5000), 3))
	play(event(LIFT, COMPLETE, delay, 7, 7) for delay in transfer)

	require(arm.call("fixture_heights", CYCLE, STATE) == 1)
	heights = tuple(z+1480 for z in unpack("<100h", arm.memory(STATE, 200)))
	measured = (1520, *SECOND[1:])
	require(heights == measured and heights != FIRST)
	require(edges == 149898+2*STROKE+2*sum(CLEARANCE+160-z for z in measured), edges)
	print(f"PASS 100 measured points, return and park, {edges} pulse groups, {ticks} events, {micros} us scheduled")


def run(revision=18):
	require(revision in (18, 19, 20, 21))
	fixture = Path(__file__).with_name("fast_route_fixture.c")
	replay = fixture.with_name("native_repeat_grid_fixture.c")
	arm = Algorithms(f"fast-route-check-{revision}", "grid_cycle", "grid_route", "level", "center", "homing", "path", "survey", "delta",
		extra=(fixture, replay), revision=revision)
	geometry = setup(arm)
	points = [CENTER, *nodes(10, 0), CENTER]
	require(arm.call("grid_prepare", ROUTE, DELTA, 10, 0, limit=50000000) == 1)
	rows = []
	for order, (start, end) in enumerate(pairwise(points)):
		arm.set(LINE, pack("<6i2I", *start, *end, FEED, ACCELERATION))
		require(arm.call("fixture_fast_leg", ROUTE, order, LINE, STATE, limit=2000000) == 1, order)
		actual = unpack("<7I", arm.memory(STATE, 28))
		wanted = stats(geometry, start, end)
		require(actual == wanted, order, actual, wanted)
		rows.append(actual)
	_, groups, minimum, maximum, micros, limited, limited_groups = zip(*rows)
	actual = sum(groups), min(minimum), max(maximum), sum(micros), sum(limited), sum(limited_groups)
	require(actual == (149898, 625, 3041, 123148464, 1163, 67243), actual)
	print(f"PASS 101 DEV-{revision} legs, {actual[0]} groups at {actual[1]}–{actual[2]} us, {actual[3]} us total. "
		f"Carriage speed cap affected {actual[4]} segments and {actual[5]} groups.")
	check_cycle(arm, geometry, points, slack=2500 if revision >= 20 else 1000)


if __name__ == "__main__":
	run()
