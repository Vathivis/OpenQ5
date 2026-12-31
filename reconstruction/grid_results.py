"""Verify the cold grid report and export completed contacts on the PC."""
import csv
from math import isqrt
import re

from usb_client import require

# Release, fixed grid width, XY pulse groups and survey time budget.
PAIRED_PROBE_RELEASES = ("dev-17", "dev-18", "dev-19", "dev-20", "dev-21")
GRIDS = {"dev-16": (5, 84623, 960), **dict.fromkeys(PAIRED_PROBE_RELEASES, (10, 149898, 1920))}


def check_grid(rows, release="dev-16"):
	require(release in GRIDS, "Unknown grid release")
	size, xy, _ = GRIDS[release]
	require(len(rows) == size+1, "Missing grid row")
	m = re.fullmatch(rf"GRID IN:14802 XY:{xy} DOWN:([0-9]+) UP:([0-9]+) OUT:14802 COUNT:{size*size}", rows[0])
	require(m is not None, "Unexpected grid approach, path or return")
	heights = []
	for row, report in enumerate(rows[1:]):
		require(re.fullmatch(rf"ROW {row} Z:[0-9]{{4}}(?: [0-9]{{4}}){{{size-1}}}", report), "Missing or out-of-order grid row")
		heights.extend(map(int, report.partition(" Z:")[2].split(" ")))
	require(1440 <= min(heights) and max(heights) <= 1640, "Grid contact outside limits")
	# Each paired point includes a 160-step backoff followed by
	# a slow second approach. Only the second height goes in the map.
	origin = 1880+(160 if release in PAIRED_PROBE_RELEASES else 0)
	down = sum(origin-z for z in heights)
	require(int(m[1]) == down == int(m[2]), "Grid probe travel does not match the heights")
	return tuple(heights), 2*14802+xy+2*down


def point(row, col, size=5):
	# The board sends row-major heights, even on reverse travel rows.
	last = size-1
	i, j = 2*col-last, 2*row-last
	ring = max(abs(i), abs(j))
	if not ring:
		return 0, 0

	def project(v):
		n = isqrt((v*ring*7600)**2 // (last*last*(i*i+j*j)))
		return -n if v < 0 else n

	return project(i), project(j)


def inner_mean(heights):
	# A 10 by 10 grid has no point at the origin. Its four inner
	# points share a radius, and their average is a reporting datum.
	require(len(heights) in (25, 100), "Incomplete grid")
	require(all(type(z) is int and 1440 <= z <= 1640 for z in heights), "Invalid grid")
	if len(heights) == 25:
		return heights[12]
	return sum(heights[i] for i in (44, 45, 54, 55))/4


def save(path, heights):
	mean = inner_mean(heights)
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
