# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Check DEV-19 seek bounds and ideal nozzle motion after a grid stop."""
from dataclasses import dataclass
from itertools import pairwise
from math import cos, floor, hypot, isqrt, radians, sin, sqrt
from struct import pack, unpack

from machine import require
from native_delta_test import DELTA, MACHINE, POS, Q5, TOWER, machine
from native_model import Algorithms
from native_path_test import reference as segments
from native_survey_test import point

STEPS_PER_MM = 80
GRID, SURVEY_RADIUS = 10, 95*STEPS_PER_MM
LOWEST, CLEARANCE, RELEASE = 18*STEPS_PER_MM, 1880, 2*STEPS_PER_MM
FIRST_ARRIVAL = 17642
# The stop pose is an estimate from the interrupted survey.
ABORTED = (2403, 7209, 1654)
ABORTED_SEEK = (22617, 19006, 13763)


def steps(thousandths):
	return thousandths*STEPS_PER_MM//1000


def tower_xy(angle):
	radius = Q5["radius"]*STEPS_PER_MM/1000
	angle = radians(angle/1000)
	return floor(radius*cos(angle)+0.5), floor(radius*sin(angle)+0.5)


TOWERS = tuple(tower_xy(angle) for angle in Q5["angle"])
ROD = steps(Q5["rod"])
HEIGHT = steps(Q5["length"][2]-Q5["lift"])
PRINTABLE = steps(Q5["printable"])
CEILINGS = tuple(HEIGHT+isqrt(ROD**2-x*x-y*y) for x, y in TOWERS)
CONTACTS = tuple(z+trim for z, trim in zip(CEILINGS, Q5["offset"]))


def inverse(position):
	x, y, z = position
	return tuple(z+isqrt(ROD**2-(x-tx)**2-(y-ty)**2) for tx, ty in TOWERS)


def forward(carriages):
	# Subtract sphere equations to express relative X and Y in terms of
	# relative Z, then intersect that line with the first rod's sphere.
	(x0, y0), (x1, y1), (x2, y2) = TOWERS
	z0, z1, z2 = carriages
	ax, ay, az = x1-x0, y1-y0, z1-z0
	bx, by, bz = x2-x0, y2-y0, z2-z0
	determinant = ax*by-ay*bx
	square_a = (ax*ax+ay*ay+az*az)/2
	square_b = (bx*bx+by*by+bz*bz)/2
	x = (square_a*by-ay*square_b)/determinant
	y = (ax*square_b-square_a*bx)/determinant
	dx = (ay*bz-az*by)/determinant
	dy = (az*bx-ax*bz)/determinant
	a = 1+dx*dx+dy*dy
	b = 2*(x*dx+y*dy)
	c = x*x+y*y-ROD*ROD
	z = (-b-sqrt(b*b-4*a*c))/(2*a)
	return x0+x+dx*z, y0+y+dy*z, z0+z


def continuous_limits():
	# The disk is inside the reach of all three rods. Round the tower
	# radii out, then use the triangle inequality for the farthest point.
	min_projection = tuple(isqrt(ROD**2-(SURVEY_RADIUS+isqrt(x*x+y*y)+1)**2) for x, y in TOWERS)
	absolute = tuple(contact-LOWEST+RELEASE-z for contact, z in zip(CONTACTS, min_projection))
	# No rod's vertical projection can exceed its length. Z cancels when
	# comparing two seeks, so this lower bound gives conservative spreads.
	min_reference = min(CONTACTS)-LOWEST-ROD
	spread = tuple(limit-min_reference for limit in absolute)
	require(absolute == (25369, 25361, 25346), absolute)
	require(spread == (11615, 11607, 11592), spread)

	# The centered disk inside the tower triangle has radius equal to its
	# smallest edge distance. In every direction, some tower has at least
	# that much projection. Therefore for radius <= twice this distance
	# that tower is no farther from the nozzle than it is from the center.
	edges = tuple(pairwise((*TOWERS, TOWERS[0])))
	support = tuple((ax*by-ay*bx)/hypot(bx-ax, by-ay) for (ax, ay), (bx, by) in edges)
	require(2*min(support) > SURVEY_RADIUS, support)
	first = HEIGHT+max(Q5["offset"])-LOWEST+RELEASE
	require(FIRST_ARRIVAL == HEIGHT+RELEASE and first == 16228 and first < FIRST_ARRIVAL, first)
	return absolute, spread, first


def check_arm(arm, position, absolute, spread):
	arm.set(POS, pack("<3i", *position))
	require(arm.call("delta_at", DELTA, POS, TOWER) == 1, position)
	carriages = inverse(position)
	require(unpack("<3i", arm.memory(TOWER, 12)) == carriages, position, carriages)
	seek = tuple(contact-z for contact, z in zip(CONTACTS, carriages))
	first = min(seek)
	require(0 < first <= FIRST_ARRIVAL, position, seek)
	# These bounds apply after the first stable switch. Before that,
	# every carriage retains the first-arrival limit.
	limits = tuple(max(FIRST_ARRIVAL, min(cap, first+gap)) for cap, gap in zip(absolute, spread))
	require(all(used <= limit for used, limit in zip(seek, limits)), position, seek, limits)
	return seek


@dataclass
class Trace:
	contacts: list
	max_radius: float
	max_lateral: float
	drop: float
	lowest_descent: float | None


def trace(position, seek):
	initial = inverse(position)
	start_x, start_y, start_z = forward(initial)
	require(hypot(start_x-position[0], start_y-position[1]) < 2 and abs(start_z-position[2]) < 2, position)
	first = min(seek)
	# All towers moving together give an exact vertical translation.
	# Sample every group after the first contact, when their motion differs.
	peak = previous = start_z+first
	result = Trace([], hypot(start_x, start_y), 0, 0, None)
	for group in range(first, max(seek)+1):
		carriages = tuple(start+min(group, limit) for start, limit in zip(initial, seek))
		x, y, z = forward(carriages)
		if group in seek:
			for (tx, ty), height in zip(TOWERS, carriages):
				require(abs((x-tx)**2+(y-ty)**2+(z-height)**2-ROD**2) < 0.01, position, group)
			result.contacts.append((group, (x, y, z)))
		result.max_radius = max(result.max_radius, hypot(x, y))
		result.max_lateral = max(result.max_lateral, hypot(x-start_x, y-start_y))
		peak = max(peak, z)
		result.drop = max(result.drop, peak-z)
		if z < previous-1e-8:
			result.lowest_descent = z if result.lowest_descent is None else min(z, result.lowest_descent)
		previous = z
	return result


def run():
	arm = Algorithms("edge-geometry", "delta", revision=19)
	arm.set(MACHINE, machine(Q5))
	require(arm.call("delta_setup", DELTA, MACHINE) == 1)
	coordinates = tuple(zip(*TOWERS))
	expected = (*coordinates[0], *coordinates[1], *([ROD**2]*3), *CEILINGS, *Q5["offset"], PRINTABLE, HEIGHT)
	require(unpack("<17i", arm.memory(DELTA, 68)) == expected)
	absolute, spread, first = continuous_limits()
	points = [point(GRID, 0, order)[:2] for order in range(GRID*GRID)]
	waypoints = [(0, 0, CLEARANCE), *((x, y, CLEARANCE) for x, y in points[:94])]
	xy_groups = sum(max(map(abs, s[:3])) for start, end in pairwise(waypoints)
		for s in segments(expected, start, end, 2400, 300, 0))
	require(xy_groups == 134821 and (*points[93], CLEARANCE-(47883-47657)) == ABORTED)
	aborted_seek = check_arm(arm, ABORTED, absolute, spread)
	require(aborted_seek == ABORTED_SEEK and sum(s > FIRST_ARRIVAL for s in aborted_seek) == 2, aborted_seek)
	aborted = trace(ABORTED, aborted_seek)
	require(aborted.lowest_descent is None and aborted.max_radius < SURVEY_RADIUS)
	for (count, xyz), axis in zip(aborted.contacts, (2, 1, 0)):
		require(count == aborted_seek[axis], aborted.contacts)
		print(f"Point 94 contact {'XYZ'[axis]} after {count} groups at "
			f"{tuple(round(v, 2) for v in xyz)} steps")

	low_seek = [check_arm(arm, (x, y, LOWEST), absolute, spread) for x, y in points]
	for x, y in points:
		for z in (LOWEST-RELEASE, CLEARANCE):
			check_arm(arm, (x, y, z), absolute, spread)
	traces = [trace((*xy, LOWEST), seek) for xy, seek in zip(points, low_seek)]
	max_first = max(map(min, low_seek))
	max_seek = tuple(map(max, zip(*low_seek)))
	max_radius = max(t.max_radius for t in traces)
	max_lateral = max(t.max_lateral for t in traces)
	reversals = [t for t in traces if t.lowest_descent is not None]
	max_drop = max(t.drop for t in reversals)
	min_descent = min(t.lowest_descent for t in reversals)
	require(max_first == 15765 and max_seek == (25204, 25196, 25112), max_first, max_seek)
	require(max_radius < PRINTABLE and 7600 < max_radius < 7601 and 7625 < max_lateral < 7626)
	require(len(reversals) == 38 and 357 < max_drop < 358 and 16887 < min_descent < 16888)
	print(f"PASS 301 ARM points; absolute limits {absolute}, spreads {spread}, "
		f"continuous first arrival at most {first} steps")
	print(f"100 grid starts at Z18: longest first arrival {max_first}, maximum seeks {max_seek}, "
		f"maximum radius {max_radius/STEPS_PER_MM:.4f} mm, lateral movement up to {max_lateral/STEPS_PER_MM:.2f} mm")
	print(f"{len(reversals)} starts descend after first contact; largest drop {max_drop/STEPS_PER_MM:.2f} mm, "
		f"lowest position during descent {min_descent/STEPS_PER_MM:.2f} mm")


if __name__ == "__main__":
	run()
