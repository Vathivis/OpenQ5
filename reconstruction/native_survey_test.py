# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Test G33 point generation and interpolation in the native ARM implementation."""
import math
from struct import pack, unpack
import sys

from machine import SRAM, require
from native_model import Algorithms

SURVEY, NODE, Z = SRAM+1024, SRAM+2048, SRAM+2064


def point(n, rim, order):
	row, col = divmod(order, n)
	if row%2:
		col = n-1-col
	i, j = 2*col-n+1, 2*row-n+1
	ring = max(abs(i), abs(j))
	if not ring:
		return 0, 0, order
	r = ring*(89*80/(n-3) if rim and ring < n-1 else 95*80/(n-1))
	# Project in floating point independently of the integer square test.
	def project(component):
		v = math.floor(abs(component)*r/math.hypot(i, j)+1e-9)
		return -v if component < 0 else v
	return project(i), project(j), row*n+col


def height(index):
	return (index*109)%321-160


def run():
	arm = Algorithms("survey", "survey")
	call = arm.call

	def correction(x, y):
		ok = call("survey_correction", SURVEY, x, y, Z)
		return unpack("<i", arm.memory(Z, 4))[0] if ok else None

	def begin(n, rim):
		return call("survey_begin", SURVEY, n, rim)

	def record(z):
		return call("survey_record", SURVEY, NODE, z)

	def next_point():
		if call("survey_next", SURVEY, NODE):
			return unpack("<iiI", arm.memory(NODE, 12))

	require(correction(0, 0) is None and not next_point())
	for args in ((0, 0), (4, 0), (14, 0), (13, 88), (5, 95), (0xffffffff, 89)):
		require(not begin(*args) and not call("grid_point", *args, 0, NODE))
	total = 0
	previous = None
	for n in range(5, 14):
		for rim in (0, 89):
			require(begin(n, rim))
			points = set()
			for k in range(n*n):
				x, y, index = next_point()
				require((x, y, index) == point(n, rim, k), n, rim, k, x, y, index, point(n, rim, k))
				require((x, y) not in points and x*x+y*y <= 7600**2)
				points.add((x, y))
				require(correction(0, 0) == previous)
				require(record(height(index)))
			require(not next_point() and not call("grid_point", n, rim, n*n, NODE))
			require(len(points) == n*n and ((0, 0) in points) == (n%2 == 1))
			for k in range(n*n):
				x, y, index = point(n, rim, k)
				require((-x, -y) in points)
				require(correction(x, y) == height(index), n, rim, k, correction(x, y), height(index))
			previous = correction(0, 0)
			require(previous is not None)
			for angle in range(0, 360, 5):
				r = math.radians(angle)
				for distance in (1, 481, 2875, 5392, 7119, 7121, 7600, 8150):
					x = round(distance*math.cos(r))
					y = round(distance*math.sin(r))
					require(-160 <= correction(x, y) <= 160)
			for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (3, 4)):
				scale = math.hypot(dx, dy)
				def edge(radius):
					return correction(round(dx*radius/scale), round(dy*radius/scale))
				require(edge(7600) == edge(8400))
			total += n*n
	for args in ((8401, 0), (0, -8401), (8000, 8000), (-2**31, 0), (0, 2**31-1)):
		require(correction(*args) is None)
	before = [correction(*point(13, 89, k)[:2]) for k in range(169)]
	for invalid in (-161, 161, -2**31, 2**31-1):
		require(begin(9, 0) and next_point() and not record(invalid) and not next_point())
	for i in range(3):
		require(begin(10, 89))
		node = list(next_point())
		node[i] += 1
		arm.set(NODE, pack("<iiI", *node))
		require(not record(0) and not next_point())
	require(begin(13, 0))
	for _ in range(168):
		require(next_point() and record(74))
	call("survey_abort", SURVEY)
	require(not next_point() and not record(1))
	require([correction(*point(13, 89, k)[:2]) for k in range(169)] == before)
	print("PASS native survey:", total, "nodes across 18 layouts, 10368 interior and rim queries,",
		"invalid heights and coordinates, abort at 168/169", flush=True)


if __name__ == "__main__":
	require(len(sys.argv) == 1)
	run()
