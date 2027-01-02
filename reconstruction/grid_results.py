"""Verify the grid report and export completed contacts on the PC."""
import csv
from math import cos, isqrt, radians
import re

from usb_client import require

# Release, fixed grid width, XY pulse groups and survey time budget.
RINGS_RELEASE = "dev-22"
RINGS_RELEASES = (RINGS_RELEASE, "dev-23", "dev-24", "dev-25", "dev-26", "dev-27", "dev-28", "dev-29", "dev-29c")
PAIRED_PROBE_RELEASES = ("dev-17", "dev-18", "dev-19", "dev-20", "dev-21", *RINGS_RELEASES)
GRIDS = {"dev-16": (5, 84623, 960), **dict.fromkeys(PAIRED_PROBE_RELEASES, (10, 149898, 1920))}
RINGS_RADII = (83, 89, 95)
RING_POINTS = 36
RING_BLOCK_SIZE = 9
RING_BLOCKS = RING_POINTS//RING_BLOCK_SIZE
RINGS_TOTAL = 100+len(RINGS_RADII)*RING_POINTS
RINGS_ROW_COUNT = 10+len(RINGS_RADII)*RING_BLOCKS
RINGS_XY_GROUPS = 191217
RINGS_INNER_RADIUS = 6160
# Angles are in thirds of a degree. Handle rational cosine values
# exactly so truncation does not lose a step at axes or multiples of 60 degrees.
EXACT_COSINE_HALVES = {0: 2, 180: 1, 270: 0, 360: -1, 540: -2, 720: -1, 810: 0, 900: 1}


def check_grid(rows, release="dev-16", *, rings=False):
	require(release in GRIDS, "Unknown grid release")
	require(not rings or release in RINGS_RELEASES, "Unknown ring survey release")
	size, xy, _ = GRIDS[release]
	label, count, report_rows = "GRID", size*size, size
	if rings:
		label, count, report_rows = "RINGS", RINGS_TOTAL, RINGS_ROW_COUNT
		xy = RINGS_XY_GROUPS
	require(len(rows) == report_rows+1, "Missing grid row")
	m = re.fullmatch(rf"{label} IN:14802 XY:{xy} DOWN:([0-9]+) UP:([0-9]+) OUT:14802 COUNT:{count}", rows[0])
	require(m is not None, "Unexpected grid approach, path or return")
	heights = []
	for row, report in enumerate(rows[1:size+1]):
		require(re.fullmatch(rf"ROW {row} Z:[0-9]{{4}}(?: [0-9]{{4}}){{{size-1}}}", report), "Missing or out-of-order grid row")
		heights.extend(map(int, report.partition(" Z:")[2].split(" ")))
	if rings:
		blocks = ((radius, block) for radius in RINGS_RADII for block in range(RING_BLOCKS))
		for (radius, block), report in zip(blocks, rows[size+1:]):
			require(re.fullmatch(rf"RING {radius} {block} Z:[0-9]{{4}}(?: [0-9]{{4}}){{{RING_BLOCK_SIZE-1}}}", report),
				"Missing or out-of-order ring block")
			heights.extend(map(int, report.partition(" Z:")[2].split(" ")))
	require(1440 <= min(heights) and max(heights) <= 1640, "Grid contact outside limits")
	# Each paired point includes a 160-step backoff followed by
	# a slow second approach. Only the second height goes in the map.
	origin = 1880+(160 if release in PAIRED_PROBE_RELEASES else 0)
	down = sum(origin-z for z in heights)
	require(int(m[1]) == down == int(m[2]), "Grid probe travel does not match the heights")
	return tuple(heights), 2*14802+xy+2*down


def point(row, col, size=5, *, radius=7600):
	# The board sends row-major heights, even on reverse travel rows.
	last = size-1
	i, j = 2*col-last, 2*row-last
	ring = max(abs(i), abs(j))
	if not ring:
		return 0, 0

	def project(v):
		n = isqrt((v*ring*radius)**2 // (last*last*(i*i+j*j)))
		return -n if v < 0 else n

	return project(i), project(j)


def ring_point(k, j):
	radius = RINGS_RADII[k]*80
	angle = 400-40*k+30*j

	def project(thirds):
		thirds %= 1080
		if thirds in EXACT_COSINE_HALVES:
			return radius*EXACT_COSINE_HALVES[thirds]//2
		return int(radius*cos(radians(thirds/3)))

	return project(angle), project(angle-270)


def inner_mean(heights):
	# A 10 by 10 grid has no point at the origin. Its four inner
	# points share a radius, and their average is a reporting datum.
	require(len(heights) in (25, 100, RINGS_TOTAL), "Incomplete grid")
	require(all(type(z) is int and 1440 <= z <= 1640 for z in heights), "Invalid grid")
	if len(heights) == 25:
		return heights[12]
	return sum(heights[i] for i in (44, 45, 54, 55))/4


def save_rings(path, heights, mean):
	with path.open("x", encoding="utf-8", newline="") as out:
		writer = csv.writer(out)
		writer.writerow(("index", "order", "kind", "row", "column", "radius_mm", "ring_point", "x_mm", "y_mm",
			"contact_steps", "contact_mm", "from_saved_probe_mm", "from_inner_mean_mm"))
		for index, z in enumerate(heights):
			if index < 100:
				row, col = divmod(index, 10)
				order = 10*row+(9-col if row%2 else col)
				position = (index, order, "grid", row, col, "", "")
				x, y = point(row, col, 10, radius=RINGS_INNER_RADIUS)
			else:
				k, j = divmod(index-100, RING_POINTS)
				position = (index, index, "ring", "", "", RINGS_RADII[k], j)
				x, y = ring_point(k, j)
			writer.writerow((*position, f"{x/80:.4f}", f"{y/80:.4f}", z, f"{z/80:.4f}", f"{(z-1480)/80:.4f}",
				f"{(z-mean)/80:.6f}"))


def save(path, heights):
	mean = inner_mean(heights)
	if len(heights) == RINGS_TOTAL:
		save_rings(path, heights, mean)
		return
	size = isqrt(len(heights))
	difference = "from_center_mm" if size == 5 else "from_inner_mean_mm"
	with path.open("x", encoding="utf-8", newline="") as out:
		writer = csv.writer(out)
		writer.writerow(("row", "column", "x_mm", "y_mm", "contact_steps", "contact_mm",
			"from_saved_probe_mm", difference))
		for index, z in enumerate(heights):
			row, col = divmod(index, size)
			x, y = point(row, col, size)
			offset = (z-mean)/80
			writer.writerow((row, col, f"{x/80:.4f}", f"{y/80:.4f}", z, f"{z/80:.4f}",
				f"{(z-1480)/80:.4f}", f"{offset:.4f}" if size == 5 else f"{offset:.6f}"))
