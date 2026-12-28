"""Check G32 control flow, coordinate updates, reports, storage and probe failures."""
from itertools import product
from random import Random
from struct import pack

from unicorn import arm_const as arm

from machine import require
from probe_test import command, record, OFFSETS, TABLE, TOOLS
from thermal_plane_test import (CURRENT, DERIVED, FLAGS, MIRROR, MOTION, PLANNED,
	SERVICES, bits, setup)
import reports

COMMAND = 0x20000600
FEED = MOTION+0x1ac
HEIGHT = MOTION+0x1a4
ORIGIN = MOTION+0xf0
MATRIX = 0x2000cd0c
IDENTITY = pack("<9f", 1, 0, 0, 0, 1, 0, 0, 0, 1)
BASE = pack("<3f", 0.125, 0.25, 5)
HOOKS = (*SERVICES, "home_axes", "ascii_command", "settings_store")


def prepare(pair, option, geometry, correction, auto, endstop, lift=bits(1), z=1280,
		active=True, **kwargs):
	points, travel, vertical = setup(pair, geometry=geometry, delta=int(geometry == 3),
		correction=correction, **kwargs)
	pair.write(COMMAND, (0x400 if option is not None else 0) | 4, 2)
	pair.write(COMMAND+0x20, (option if option is not None else 37) & 0xffffffff)
	pair.write(DERIVED+11, endstop, 1)
	pair.write(PLANNED, pack("<3i", 32, -96, z))
	pair.write(OFFSETS, pack("<3f", 0.5, 0.25, 1.5))
	pair.write(ORIGIN, pack("<3f", 11, 12, 13))
	pair.write(TABLE+0x24, TOOLS if active else 0)
	pair.write(TOOLS+4, pack("<3i", 32, -16, 0))
	pair.write(FLAGS, 3 | (32 if auto else 0), 1)
	pair.write(MIRROR+0x328, lift)
	pair.write(MATRIX, pack("<9f", 0, -1, 0, 1, 0, 0, 0, 0, 1))
	pair.write(FEED, bits(34.5))
	pair.write(HEIGHT, pack("<2f", 201, 0.25))
	pair.write(MOTION+0x4c, pack("<8f", 500, 300, 240, 1500, 800, 400, 180, 1300))
	pair.write(MOTION+0xc4, bits(15))
	pair.write(MOTION+0x148, bits(95))
	pair.write(MIRROR+0x371, bits(235))
	pair.write(MIRROR+0x385, pack("<3f", 210, 330, 90))
	pair.write(MIRROR+0x39d, bits(92))

	def home(m, x, y, z, _):
		require(x == y == z == 1)
		m.events.append(("home", m.read(FLAGS, 1), m.read(MOTION+40, 1), m.read(FEED)))
		m.write(FEED, bits(11))

	def store(m, reset, *_):
		require(reset == 0)
		m.events.append(("store", m.read(HEIGHT), m.read(FLAGS, 1), m.read(MOTION+40, 1),
			bytes(m.cpu.mem_read(MATRIX, 36))))

	def approach(m, x, y, z, e):
		if z == bits(999999):
			return travel(m, x, y, z, e)
		sp = m.cpu.reg_read(arm.UC_ARM_REG_SP)
		require(x == y == e == bits(999999) and m.read(sp) == bits(15))
		m.events.append(("approach", z))
		m.write(CURRENT+8, z)
		return 1

	def move(m, x, y, z, e):
		sp = m.cpu.reg_read(arm.UC_ARM_REG_SP)
		if m.read(sp+8):
			return vertical(m, x, y, z, e)
		require(not record(m, x, y, z, e))
		m.write(FEED, bits(17))

	pair.mock("home_axes", home)
	pair.mock("settings_store", store)
	pair.mock("ascii_command", command)
	pair.mock("move_to", approach)
	pair.mock("probe_move", move)
	return points


def exercise(pair, option=None, geometry=3, correction=1, auto=1, endstop=1,
		linked=False, plane=BASE, tilted=False, **kwargs):
	points = prepare(pair, option, geometry, correction, auto, endstop, **kwargs)

	def read_plane(m, address, *_):
		require(m.cpu.mem_read(MATRIX, 36) == IDENTITY)
		require(m.cpu.mem_read(ORIGIN, 12) == bytes(12))
		require(not m.read(MOTION+40, 1) and not m.read(FLAGS, 1) & 32)
		m.events.append(("plane", m.read(FEED), bytes(m.cpu.mem_read(OFFSETS, 12))))
		if tilted:
			m.write(FLAGS, m.read(FLAGS, 1) | 32, 1)
		if plane is None:
			return 0
		m.write(address, plane)
		return 1

	if not linked:
		pair.mock("probe_plane", read_plane)
	result = pair.call("g32_level", COMMAND, results=1, limit=12000000)
	m = pair.original
	text = reports.output(m)
	failure = kwargs.get("fault") is not None if linked else plane is None
	require(result == int(not failure) and (b"autoleveling canceled" in text) == failure)
	require(sum(e[0] == "home" for e in m.events) == (1+result if geometry == 3 else 0))
	require(m.events.count(("empty",)) == 1+result)
	require(m.cpu.mem_read(ORIGIN, 12) == bytes(12))
	require((b"Autoleveling disabled" in text) == bool(auto))
	require((b"Transformation matrix:" in text) == bool(result))
	require((b"Z after rotation:" in text) == bool(result and endstop == 1))
	require((b"Printer height:" in text) == bool(result and endstop == 1 and option != 0))
	require(sum(e[0] == "store" for e in m.events) == int(result and option is not None and option >= 2))
	if failure:
		require(m.read(FEED) == bits(17) and not m.read(FLAGS, 1) & 32)
		require(m.read(MOTION+40, 1) == 0 and m.cpu.mem_read(MATRIX, 36) == IDENTITY)
		require(m.cpu.mem_read(OFFSETS, 12) == pack("<3f", -0.125, 0.5, 0))
	else:
		require(m.read(FEED) == bits(34.5) and m.read(FLAGS, 1) & 32)
		require(m.read(MOTION+40, 1) == int(bool(correction)))
		require(m.read(HEIGHT+4) == 0)
		if option == 0 or endstop != 1:
			require(m.read(HEIGHT) == bits(201))
		if kwargs.get("active", True):
			require(m.cpu.mem_read(OFFSETS, 12) == pack("<3f", -0.5, 0.25, 0))
		if linked:
			expected = {0: 3, 1: kwargs.get("size", 2)**2, 2: 4}.get(kwargs["method"], 0)
			require(len(points[m]) == expected)
	return text


def isolated(pair):
	for option, geometry, correction, auto, endstop in product((None, -1, 0, 1, 2, 3),
			(0, 3), (0, 1), (0, 1), (0, 1, 2)):
		for plane in (BASE, None):
			exercise(pair, option, geometry, correction, auto, endstop, plane=plane, buffered=bool(auto))
	for option, lift, z, tilted in product((-2147483648, 2147483647),
			(bits(-2), 0, bits(1.7), bits(40), 0x7f800000, 0x7fc01234),
			(-128, 128, 1280), (False, True)):
		exercise(pair, option, geometry=0, lift=lift, z=z, tilted=tilted, active=False)
	rng = Random(0x33904)
	planes = [bytes(12), pack("<3I", 0x7fc12345, 0x80000000, 0xff800000),
		pack("<3f", 0.01, -0.02, 1e9), pack("<3I", 1, 0x7f7fffff, 0xff7fffff)]
	planes.extend(rng.randbytes(12) for _ in range(128))
	for i, plane in enumerate(planes):
		exercise(pair, i % 4, 0 if i & 1 else 3, 0, 0, 1, plane=plane)


def linked_contacts(pair):
	for method, geometry, option, fault in product((0, 1, 2), (0, 3), (None, 0, 2),
			(None, "early", "missing", "stuck", "sentinel")):
		text = exercise(pair, option, geometry, linked=True, method=method, fault=fault, nth=3, stage=1)
		require((b"plane: a = " in text) == (fault is None))
		require(b"Z-probe:" in text)
	# A singular fit still reaches height storage and returns success.
	for geometry, (method, size) in product((0, 3), ((255, 2), (1, 0), (1, 1))):
		text = exercise(pair, 2, geometry, linked=True, method=method, size=size)
		require(b"CurrentZ:NAN" in text and b"Error:G32 " in text)
		require(pair.original.read(HEIGHT) == 0xffffffff)
		require(pair.original.read(PLANNED+8) == 0x7fffffff)


def limits(pair):
	# A nonfinite fitted height can still reach update_kinematics.
	# Check both signs and the corresponding conversion for all axes.
	values = (0, 0x80000000, 1, bits(-1), bits(103.25), 0x7f7fffff,
		0x7f800000, 0xff800000, 0x7fc12345, 0xffffffff, 0x7fffffff, 0xff800001)
	for geometry, axis, field, word in product((0, 3), range(3), (0, 4), values):
		prepare(pair, 1, geometry, 0, 0, 1)
		pair.write(MOTION+0x194+8*axis+field, word)
		pair.call("update_kinematics", limit=1000000)
		if axis == 2 and field == 0 and word in (0x7fffffff, 0xffffffff):
			expected = 0x80000000 if word == 0x7fffffff else 0x7fffffff
			require(pair.original.read(MOTION+0x184) == expected)


def verify(pair):
	with pair.intercept(*HOOKS, "probe_plane"):
		isolated(pair)
		limits(pair)
	with pair.intercept(*HOOKS):
		linked_contacts(pair)
