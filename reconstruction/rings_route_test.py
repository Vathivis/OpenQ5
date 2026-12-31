# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Compare all ring points, step groups and measurements offline."""
from itertools import batched, pairwise, repeat
from math import cos, hypot, pi, sin, trunc
from pathlib import Path
from struct import pack, unpack

from fast_route_test import ACCELERATION, FEED, lift, ramp, stats, touch, travel
from fast_route_test import check_cycle as square_cycle
from grid_route_test import CENTER, CLEARANCE, LINE, ROUTE, nodes as square_nodes
from machine import require
from native_delta_test import DELTA, MACHINE, Q5, project, setup
from native_grid_cycle_test import APPROACH, COMPLETE, LIFT, MEASURE, RETURN, SETTLE, TRAVEL
from native_grid_cycle_test import CYCLE, ORIGIN, OUTPUT, STATE, STROKE, TOP, TOWERS
from native_model import Algorithms
from native_repeat_grid_test import event

POINTS, XY = 208, 191217


def location(order):
	if order < 100:
		row, col = divmod(order, 10)
		if row % 2:
			col = 9-col
		x, y = 2*col-9, 2*row-9
		scale = 6160*max(abs(x), abs(y))/(9*hypot(x, y))
		return trunc(x*scale), trunc(y*scale), row*10+col
	ring, point = divmod(order-100, 36)
	radius = 80*(83+6*ring)
	angle = (400-40*ring+30*point)*pi/540
	xy = tuple(radius*f(angle) for f in (cos, sin))
	# Exact axes and half-radii can be one floating-point unit away.
	return *(round(v) if abs(v-round(v)) < 1e-8 else trunc(v) for v in xy), order


def locations(arm):
	points = []
	for order in range(POINTS):
		want = location(order)
		require(arm.call("rings_point", order, STATE) == 1, order)
		require(unpack("<iiI", arm.memory(STATE, 12)) == want, order, want)
		points.append(want)
	require(sorted(i for _, _, i in points) == list(range(POINTS)))
	require(len({(x, y) for x, y, _ in points}) == POINTS)
	require(points[142] == (-7120, 0, 142))
	for order in (POINTS, 0xffffffff):
		arm.set(STATE, b"\x93"*12)
		require(not arm.call("rings_point", order, STATE) and arm.memory(STATE, 12) == b"\x93"*12)
	return points


def route(arm, geometry, points):
	require(arm.call("rings_prepare", ROUTE, DELTA, limit=50_000_000) == 1)
	rows = []
	for order, (start, end) in enumerate(pairwise(points)):
		arm.set(LINE, pack("<6i2I", *start, *end, FEED, ACCELERATION))
		require(arm.call("fixture_fast_leg", ROUTE, order, LINE, STATE, limit=2_000_000) == 1, order)
		actual = unpack("<7I", arm.memory(STATE, 28))
		wanted = stats(geometry, start, end)
		require(actual == wanted, order, actual, wanted)
		rows.append(actual)
	_, groups, minimum, maximum, micros, limited, limited_groups = zip(*rows)
	actual = sum(groups), min(minimum), max(maximum), sum(micros), sum(limited), sum(limited_groups)
	require(actual == (XY, 625, 3041, 184728725, 611, 29121), actual)
	require(not arm.call("fixture_fast_leg", ROUTE, POINTS+1, LINE, STATE))
	print(f"PASS {POINTS} points and {len(rows)} legs, {actual[0]} groups at {actual[1]}–{actual[2]} µs, "
		f"{actual[3]} µs XY", flush=True)


def contact(index):
	if index < 2:
		return ((1441, 1440), (1639, 1640))[index]
	first = 1460+(index*37)%161
	return first, first+(1+index%20)*(1 if index % 2 else -1)


def cycle(arm, geometry, points, nodes):
	size = arm.call("fixture_fast_cycle_size")
	arm.set(ORIGIN, pack("<3i", *TOP))
	arm.set(TOWERS, pack("<3i", *project(geometry, TOP)))
	require(arm.call("rings_arm", CYCLE, DELTA, MACHINE, limit=50_000_000) == 1)
	require(not arm.call("grid_start", CYCLE, ORIGIN, TOWERS))
	require(arm.call("fixture_rings_private", CYCLE) == 1)

	def incomplete():
		require(not arm.call("grid_complete", CYCLE))
		for index in (0, 99, 100, 207):
			require(not arm.call("rings_height", CYCLE, index))

	ticks = edges = elapsed = 0

	def play(events, fault=None):
		nonlocal ticks, edges, elapsed
		for batch in batched(events, 1024):
			arm.set(OUTPUT, pack(f"<{len(batch)}I", *batch))
			n = arm.call("fixture_replay", CYCLE, OUTPUT, len(batch), STATE, limit=3_000_000)
			error, = unpack("<I", arm.memory(STATE, 4))
			if fault:
				require(n == len(batch)-1 and error and arm.m.string(error) == fault, n, ticks)
			else:
				require(n == len(batch) and not error, n, ticks, arm.m.string(error) if error else "Incomplete")
				ticks += n
				edges += sum(bool(word & 7) for word in batch)
				elapsed += sum(word >> 16 for word in batch)

	incomplete()
	transfer = [ramp(sent, STROKE) for sent in range(STROKE)]
	play(event(APPROACH, TRAVEL, delay, 7) for delay in transfer)
	for order, (_, _, index) in enumerate(nodes):
		leg = travel(geometry, points[order], points[order+1])
		if order == 100:
			# Recover the test snapshot after exercising the XY input guard.
			# The real run aborts on this failure.
			word = next(leg)
			snapshot = arm.memory(CYCLE, size)
			play([word | (1 << 7)], b"GRID INPUT")
			incomplete()
			arm.set(CYCLE, snapshot)
			play([word])
		play(leg)
		first, second = contact(index)
		play(touch(CLEARANCE-first, late=index in (0, 100)))
		play(lift(160))
		play(touch(first+160-second, slow=True, late=index == 207))
		if index == 207:
			# A short contact during the final retraction must discard the run.
			snapshot = arm.memory(CYCLE, size)
			up = list(lift(CLEARANCE-second))
			play([up[0], up[1] & ~(7 << 6), up[2] & ~(7 << 6), up[3], up[4] | (7 << 6)], b"GRID STUCK")
			incomplete()
			arm.set(CYCLE, snapshot)
		play(lift(CLEARANCE-second))
		if order in (99, 100, 207):
			incomplete()
	play(travel(geometry, points[-2], points[-1], RETURN))
	play(repeat(event(MEASURE, SETTLE, 5000), 3))
	incomplete()
	play(event(LIFT, COMPLETE, delay, 7, 7) for delay in transfer)
	require(arm.call("grid_complete", CYCLE) == 1 and arm.call("fixture_rings_private", CYCLE) == 1)
	measured = [arm.call("rings_height", CYCLE, index) for index in range(POINTS)]
	require(measured == [contact(index)[1] for index in range(POINTS)])
	require(not arm.call("rings_height", CYCLE, POINTS))
	require(edges == XY+2*STROKE+2*sum(CLEARANCE+160-z for z in measured), edges)
	print(f"PASS {len(measured)} second contacts, return and park, {edges} pulse groups, {ticks} events, "
		f"{elapsed} µs scheduled", flush=True)

	arm.call("fixture_rings_offsets", STATE)
	offsets = unpack("<8I", arm.memory(STATE, 32))
	snapshot = arm.memory(CYCLE, size)
	for offset, corrupt in zip(offsets, (207, 2, 10, XY-1, STROKE-1, 0, 0, XY-1)):
		arm.set(CYCLE+offset, pack("<I", corrupt))
		incomplete()
		arm.set(CYCLE, snapshot)
	arm.call("grid_reset", CYCLE)
	incomplete()
	arm.call("fixture_report_layout", STATE)
	return bytes(snapshot), unpack("<7I", arm.memory(STATE, 28)), tuple(measured), edges, ticks


def run(*, revision=22):
	fixture = Path(__file__).with_name("rings_route_fixture.c")
	other = (fixture.with_name("fast_route_fixture.c"), fixture.with_name("native_repeat_grid_fixture.c"))
	arm = Algorithms(f"rings-route-check-{revision}", "grid_cycle", "grid_route", "level", "center", "homing", "path", "survey",
		"delta", "rings", extra=(fixture, *other), revision=revision)
	nodes = locations(arm)
	points = [CENTER, *((x, y, CLEARANCE) for x, y, _ in nodes), CENTER]
	geometry = setup(arm)
	route(arm, geometry, points)
	for change in (dict(offset=(0, 40, 13)), dict(probe=(0, 0, 18501)), dict(rod=214200)):
		setup(arm, dict(Q5, **change))
		require(not arm.call("rings_arm", CYCLE, DELTA, MACHINE, limit=50_000_000), change)
		require(not arm.call("rings_height", CYCLE, 0), change)
	geometry = setup(arm)
	completed = cycle(arm, geometry, points, nodes)
	square_cycle(arm, geometry, [CENTER, *square_nodes(10, 0), CENTER], slack=2500)
	require(not arm.call("rings_height", CYCLE, 0))
	print("PASS grid/ring profile gates, no partial ring heights, and count and shape checks", flush=True)
	return completed


if __name__ == "__main__":
	run()
