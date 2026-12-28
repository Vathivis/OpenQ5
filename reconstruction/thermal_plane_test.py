"""Check all G32 contact layouts, correction, failures and the reported plane."""
from itertools import product
from math import isfinite
from random import Random
from struct import pack, unpack

from unicorn import arm_const as arm

from machine import require
from thermal_endstop_test import contacts
from probe_test import (CELLS, CONFIG, CONTACT, DERIVED, FLAGS, MIRROR, MOTION, PLANNED,
	POINTS, REMAINING, SWITCH, TOWER, bits, record)
import reports

SERVICES = ("buffer_write", "move_to", "wait_motion", "probe_move", "sample_endstops")
PLANE = 0x20000800
CURRENT = MOTION+0xd8
TRIANGLE = pack("<6f", 0, 0, 8, 0, 0, 8)
Z = pack("<3f", 0, 0, 0)
OLD = b"\x51"*12


def number(word):
	return unpack("<f", pack("<I", word))[0]


def setup(pair, method=0, size=2, geometry=3, delta=1, correction=0, stage=None, enabled=1,
		fault=None, nth=1, buffered=True, coords=TRIANGLE, offsets=Z, distances=None, pins=None):
	pair.reset()
	reports.configure(pair, buffered)
	pair.write(PLANE, OLD)
	pair.write(CONFIG+4, geometry, 1)
	pair.write(CONFIG+0xbc, bytes([enabled, method]))
	pair.write(CONFIG+0xe8, bits(size))
	pair.write(DERIVED+0x7e, delta, 1)
	pair.write(FLAGS, 3, 1)
	pair.write(MOTION, pack("<2I8iB", 0, 0, 3440, 6880, 3600, -7200, 3600, -7200, 80, 800, correction))
	pair.write(CELLS, pack("<25i", *([10]*25)))
	pair.write(MOTION+0x2c, pack("<7f", 64, 64, 64, 360, 1/64, 1/64, 1/64))
	pair.write(CURRENT, pack("<3f", 0, 0, 20))
	pair.write(MOTION+0x184, 16000)
	pair.write(TOWER, pack("<3i", 34000, 35000, 34500))
	pair.write(PLANNED, pack("<3i", 0, 0, 1280))
	pair.write(MIRROR+0x320, pack("<4f", 0.125, -0.5, 1, 5))
	pair.write(MIRROR+0x330, coords)
	pair.write(MIRROR+0x348, bits(100))
	pair.write(MIRROR+0x40c, offsets)
	pair.write(POINTS+16, bytes([int(stage is not None), stage or 0, 0, 0]))
	points = {m: [] for m in pair.machines}

	def travel(m, x, y, z, e):
		feed = m.read(m.cpu.reg_read(arm.UC_ARM_REG_SP))
		m.events.append(("travel", x, y, z, e, feed))
		require(z == e == bits(999999) and feed == bits(100))
		points[m].append((number(x), number(y)))
		m.write(CURRENT, pack("<2I", x, y))
		for axis, value in enumerate(points[m][-1]):
			step = int(value*64) if isfinite(value) else 0
			m.write(PLANNED+4*axis, step & 0xffffffff)
		# The original does not test the result of the horizontal move.
		return int(len(points[m]) % 2 == 0)

	def sample(m, *_):
		m.events.append(("sample", m.read(CONTACT), m.read(FLAGS, 1)))
		m.write(SWITCH, 128 if len(points[m]) == nth and fault == "early" else 0)

	def vertical(m, x, y, z, e):
		require(record(m, x, y, z, e) and x == y == 0 and m.events[-1][4] == bits(5))
		n = len(points[m])
		m.write(PLANNED+8, (m.read(PLANNED+8)+z) & 0xffffffff)
		for j in range(3):
			m.write(TOWER+4*j, (m.read(TOWER+4*j)+z) & 0xffffffff)
		if m.read(FLAGS, 1) & 64:
			require(z == (-32000 & 0xffffffff) and m.read(REMAINING) == 0xffffffff)
			if n == nth and fault == "missing":
				return
			px, py = points[m][-1]
			if distances is not None:
				distance = distances[n-1]
			elif isfinite(px) and isfinite(py):
				distance = 256+round(8*px + 16*py)
			else:
				distance = 256
			if n == nth and fault == "sentinel":
				distance = 256
				m.write(MIRROR+0x328, bits(-892))
			left = (32000-distance) & 0xffffffff
			m.write(REMAINING, (left + int(delta == 1)) & 0xffffffff)
			m.write(CONTACT, (m.read(TOWER+8)+left) & 0xffffffff)
		elif n == nth and fault == "stuck":
			m.write(SWITCH, 128)

	pair.mock("move_to", travel)
	if pins is None:
		pair.mock("sample_endstops", sample)
	else:
		contacts(pair, geometry, pins, previous=0, enabled=47 if pins & 128 else 63, probe=1)
	pair.mock("probe_move", vertical)
	pair.mock("wait_motion", lambda m, *_: m.events.append(("wait",)))
	return points, travel, vertical


def measure(pair, **options):
	points, _, _ = setup(pair, **options)
	result = pair.call("probe_plane", PLANE, results=1, limit=12000000)
	m = pair.original
	path = points[m]
	require(m.events.count(("wait",)) == len(path))
	require(sum(e[0] == "sample" for e in m.events) == 2*len(path))
	plane = bytes(m.cpu.mem_read(PLANE, 12))
	text = reports.output(m)
	require(bool(result) == (b"plane: a = " in text) == (plane != OLD))
	return result, path, plane, text


def normal(pair):
	for method, geometry, delta, correction, stage in product((0, 1, 2), (0, 3), (0, 1),
			(0, 1), (None, 0, 1, 2, 3)):
		result, path, plane, text = measure(pair, method=method, geometry=geometry, delta=delta,
			correction=correction, stage=stage, buffered=stage != 3)
		require(result == 1 and text.count(b"Z-probe:") == len(path))
		expected = [(0, 0), (8, 0), (0, 8)]
		if method == 1:
			expected[1:] = [(0, 8), (8, 0), (8, 8)]
		if method == 2:
			expected.append((8, 8))
		require(path == expected and (b"zCorr:" in text) == bool(correction))
		require(plane == pack("<3f", 0.125, 0.25, 5+correction*10/64), method, geometry, unpack("<3f", plane))
		m = pair.original
		require(m.read(PLANNED+8) == 1280 and m.read(FLAGS, 1) == 3)
		if stage is not None:
			count = stage+len(path)
			require(m.cpu.mem_read(POINTS+17, 3) == bytes([count % 4, int(count >= 4), 1]))


def failures(pair):
	for method, count in ((0, 3), (1, 4), (2, 4)):
		for n, fault in product(range(1, count+1), ("early", "missing", "stuck", "sentinel")):
			result, path, plane, text = measure(pair, method=method, fault=fault, nth=n, stage=0)
			require(result == 0 and len(path) == n and plane == OLD)
			require((b"Error:" in text) == (fault != "sentinel"))
			require(pair.original.read(FLAGS, 1) == (67 if fault == "missing" else 3))
			require(pair.original.read(POINTS+17, 1) == (n-1+int(fault == "sentinel")) % 4)
		for enabled, fault in product((0, 2), ("early", "stuck")):
			require(measure(pair, method=method, enabled=enabled, fault=fault)[0] == 1)
	for method in (3, 255):
		result, path, plane, text = measure(pair, method=method)
		require(result == 1 and not path and b"#error Unknown bed leveling method" in text)
		require(all(not isfinite(z) for z in unpack("<3f", plane)))
	for size, count in ((-1, 0), (0, 0), (float("nan"), 0), (0.25, 1), (1, 1), (1.01, 4),
			(2.5, 9), (3, 9), (5, 25)):
		result, path, _, _ = measure(pair, method=1, size=size, distances=[256]*count)
		require(result == 1 and len(path) == count)


def variations(pair):
	rng = Random(0x31b94)
	for method in range(3):
		for i in range(80):
			coords = pack("<6f", *(rng.uniform(-90, 90) for _ in range(6)))
			offsets = pack("<3f", *(rng.uniform(-2, 2) for _ in range(3)))
			if i < 16:
				coords = rng.randbytes(24) if i & 1 else bytes(24)
				offsets = rng.randbytes(12)
			distances = [rng.randrange(0, 32001) for _ in range(9)]
			require(measure(pair, method=method, coords=coords, offsets=offsets, distances=distances,
				size=3 if i % 4 == 0 else 2, correction=i % 2, stage=i % 4)[0] == 1)


def verify(pair):
	with pair.intercept(*SERVICES):
		normal(pair)
		failures(pair)
		variations(pair)
	with pair.intercept(*SERVICES[:-1]):
		for method, pins in product((0, 1, 2), (0, 16, 128)):
			points, _, _ = setup(pair, method=method, pins=pins)
			result = pair.call("probe_plane", PLANE, results=1, limit=12000000)
			m = pair.original
			require(result == (pins == 0) and bool(m.read(SWITCH) & 128) == bool(pins))
			require(len(points[m]) == (1 if pins else (3 if method == 0 else 4)))
			require((b"triggered before" in reports.output(m)) == bool(pins))
