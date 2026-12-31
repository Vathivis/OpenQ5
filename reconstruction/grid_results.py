"""Verify the locked DEV-16 grid report and export raw cold contacts on the PC."""
import csv
from math import isqrt
import re

from usb_client import require


def check_grid(rows):
	require(len(rows) == 6, "Expected one summary and five grid rows")
	m = re.fullmatch(r"GRID IN:14802 XY:84623 DOWN:([0-9]+) UP:([0-9]+) OUT:14802 COUNT:25", rows[0])
	require(m is not None, "Unexpected grid approach, path or return")
	heights = []
	for row, report in enumerate(rows[1:]):
		require(re.fullmatch(rf"ROW {row} Z:[0-9]{{4}}(?: [0-9]{{4}}){{4}}", report), "Missing or out-of-order grid row")
		heights.extend(map(int, report.partition(" Z:")[2].split(" ")))
	require(1440 <= min(heights) and max(heights) <= 1640, "Grid contact outside limits")
	down = sum(1880-z for z in heights)
	require(int(m[1]) == down == int(m[2]), "Grid probe travel does not match the heights")
	return tuple(heights), 2*14802+84623+2*down


def point(row, col):
	# The board sends row-major heights, even on reverse travel rows.
	i, j = 2*col-4, 2*row-4
	ring = max(abs(i), abs(j))
	if not ring:
		return 0, 0

	def project(v):
		n = isqrt((v*ring*7600)**2 // (16*(i*i+j*j)))
		return -n if v < 0 else n

	return project(i), project(j)


def save(path, heights):
	require(len(heights) == 25 and all(type(z) is int and 1440 <= z <= 1640 for z in heights), "Incomplete grid")
	with path.open("x", encoding="utf-8", newline="") as out:
		writer = csv.writer(out)
		writer.writerow(("row", "column", "x_mm", "y_mm", "contact_steps", "contact_mm",
			"from_saved_probe_mm", "from_center_mm"))
		for index, z in enumerate(heights):
			row, col = divmod(index, 5)
			x, y = point(row, col)
			writer.writerow((row, col, f"{x/80:.4f}", f"{y/80:.4f}", z, f"{z/80:.4f}",
				f"{(z-1480)/80:.4f}", f"{(z-heights[12])/80:.4f}"))
