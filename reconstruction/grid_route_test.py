# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Compare prevalidated Q5 XY routes and every DDA group with independent geometry."""
from dataclasses import dataclass
from itertools import batched, pairwise
from pathlib import Path
from struct import pack, unpack
from unittest.mock import patch

from machine import SRAM, require
from native_delta_test import DELTA, Q5, project, setup
import native_model
from native_path_test import reference
from native_survey_test import point

CLEARANCE, LOW, HIGH = 1880, 1440, 1640
PERIOD, FEED, ACCELERATION = 5000, 2400, 300
CENTER = (0, 0, CLEARANCE)
LINE, CURSOR, ROUTE, OUTPUT = (SRAM + offset for offset in (0x900, 0x1000, 0x2000, 0xa000))
BATCH = 1024
GUARD = b"openq5-route-test"


@dataclass
class RouteStats:
	groups: int = 0
	mixed: int = 0
	zero: int = 0
	slow: int = 0
	max_delay: int = 0
	min_delay: int = PERIOD

	def add(self, batch):
		for word in batch:
			step = word & 7
			positive = (word >> 3) & step
			delay = word >> 6
			self.mixed += bool(positive and positive != step)
			self.zero += step == 0
			self.slow += delay > PERIOD
			self.max_delay = max(self.max_delay, delay)
			self.min_delay = min(self.min_delay, delay)
		self.groups += len(batch)


def nodes(grid, rim):
	for order in range(grid * grid):
		x, y, _ = point(grid, rim, order)
		yield x, y, CLEARANCE


def expected_words(geometry, start, end):
	for x, y, z, duration in reference(geometry, start, end, FEED, ACCELERATION, 0):
		change = (x, y, z)
		steps = tuple(map(abs, change))
		count = max(1, *steps)
		positive = sum(1 << axis for axis, delta in enumerate(change) if delta > 0)
		bias = count // 2
		for group in range(1, count + 1):
			# The rounded cumulative count gives the active axes directly.
			# Compare adjacent time boundaries to get the group's delay.
			step = sum(1 << axis for axis, distance in enumerate(steps)
				if (group * distance + bias) // count != ((group - 1) * distance + bias) // count)
			delay = group * duration // count - (group - 1) * duration // count
			yield (delay << 6) | (positive << 3) | step


def line(start, end):
	return *start, *end, FEED, ACCELERATION


def compare_route(arm, geometry, grid, rim, size):
	points = [CENTER, *nodes(grid, rim), CENTER]
	for x, y, _ in points[1:-1]:
		for height in (LOW, HIGH, CLEARANCE):
			require(project(geometry, (x, y, height)) is not None, grid, rim, x, y, height)
	require(arm.call("grid_prepare", ROUTE, DELTA, grid, rim, limit=50000000) == 1, grid, rim)
	prepared = arm.memory(ROUTE, size)
	stats = RouteStats()
	for order, (start, end) in enumerate(pairwise(points)):
		arm.set(LINE, pack("<6i2I", *line(start, end)))
		require(arm.call("fixture_grid_start", CURSOR, ROUTE, order, LINE) == 1, grid, rim, order)
		for batch in batched(expected_words(geometry, start, end), BATCH):
			count = len(batch)
			require(arm.call("fixture_grid_read", CURSOR, OUTPUT, count, limit=2000000) == count,
				grid, rim, order, stats.groups)
			actual = arm.memory(OUTPUT, 4 * count)
			if actual != pack(f"<{count}I", *batch):
				for offset, (observed, expected) in enumerate(zip(unpack(f"<{count}I", actual), batch)):
					require(observed == expected, grid, rim, order, stats.groups + offset, observed, expected)
			stats.add(batch)
		require(arm.call("fixture_grid_read", CURSOR, OUTPUT, 1) == 0, grid, rim, order)
	require(arm.call("fixture_grid_total", ROUTE, grid, rim) == stats.groups, grid, rim, stats)
	require(arm.memory(ROUTE, size) == prepared, "Prepared route changed while loading or stepping", grid, rim)
	require(stats.min_delay >= 200 and not stats.zero and not stats.slow, grid, rim, stats)
	return stats


def rejected_routes(arm):
	first_line = line(CENTER, next(nodes(5, 0)))
	arm.set(LINE, pack("<6i2I", *first_line))
	require(arm.call("grid_load", ROUTE, 0, LINE, CURSOR) == 0, "Blank route loaded")
	require(arm.call("grid_prepare", ROUTE, DELTA, 5, 0, limit=50000000) == 1)
	for order in (1, 26, 0xffffffff):
		require(arm.call("grid_load", ROUTE, order, LINE, CURSOR) == 0, "Wrong order accepted", order)
	for field in range(len(first_line)):
		wrong = list(first_line)
		wrong[field] += 1
		arm.set(LINE, pack("<6i2I", *wrong))
		require(arm.call("grid_load", ROUTE, 0, LINE, CURSOR) == 0, "Wrong line field accepted", field)
	arm.set(LINE, pack("<6i2I", *first_line))
	require(arm.call("grid_load", ROUTE, 0, LINE, CURSOR) == 1, "Good route lost after load rejection")
	for grid, rim in ((4, 0), (14, 0), (5, 88), (5, 95)):
		require(arm.call("grid_prepare", ROUTE, DELTA, 5, 0, limit=50000000) == 1)
		require(arm.call("grid_prepare", ROUTE, DELTA, grid, rim) == 0, "Invalid layout accepted", grid, rim)
		require(arm.call("grid_load", ROUTE, 0, LINE, CURSOR) == 0, "Failed prepare left a route active", grid, rim)
	for geometry in (dict(Q5, printable=94999), dict(Q5, length=(105000, 105000, 23000))):
		setup(arm, Q5)
		require(arm.call("grid_prepare", ROUTE, DELTA, 5, 0, limit=50000000) == 1)
		setup(arm, geometry)
		require(arm.call("grid_prepare", ROUTE, DELTA, 5, 0, limit=50000000) == 0, "Invalid geometry accepted", geometry)
		require(arm.call("grid_load", ROUTE, 0, LINE, CURSOR) == 0, "Geometry failure left a route active")
	setup(arm, Q5)
	print("PASS blank route, incorrect order and line fields, invalid layout and geometry", flush=True)


def run():
	fixture = Path(__file__).with_name("grid_route_fixture.c")
	with patch.object(native_model, "OUT", Path("build")):
		arm = native_model.Algorithms("grid-route-check", "grid_route", "path", "survey", "delta",
			extra=(fixture,), revision=16)
	geometry = setup(arm)
	size = arm.call("fixture_grid_size")
	require(0 < size and ROUTE + size + len(GUARD) < OUTPUT, size)
	guards = (ROUTE - len(GUARD), ROUTE + size, OUTPUT - len(GUARD), OUTPUT + BATCH * 4)
	for address in guards:
		arm.set(address, GUARD)
	rejected_routes(arm)
	for grid in range(5, 14):
		for rim in (0, 89):
			stats = compare_route(arm, geometry, grid, rim, size)
			if (grid, rim) == (5, 0):
				require((stats.groups, stats.mixed, stats.max_delay) == (84623, 33478, 3209), stats)
			require(all(arm.memory(address, len(GUARD)) == GUARD for address in guards), "Scratch guard changed")
			print(f"PASS grid {grid} rim {rim}: {stats.groups} groups, {stats.mixed} mixed, "
				f"{stats.min_delay}..{stats.max_delay} us, {stats.zero} zero masks, {stats.slow} over {PERIOD} us",
				flush=True)


if __name__ == "__main__":
	run()
