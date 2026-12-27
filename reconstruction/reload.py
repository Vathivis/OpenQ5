"""Check the settings version transitions, startup selection and M206 field masks."""
from itertools import product
from random import Random
from struct import pack

from bed import FLAGS, MATRIX, MOTION, setup
from configuration import CONFIG, DERIVED
from machine import require
from settings import MIRROR
import reports

BED = 0x200016cc
TOOL = 0x20001324
COMMAND = 0x20000e00
IDENTITY = pack("<9f", 1, 0, 0, 0, 1, 0, 0, 0, 1)


def prepare(pair, rng, version=16, mode=3, tools=1, bed=1):
	setup(pair, rng)
	pair.write(CONFIG+4, mode, 1)
	pair.write(CONFIG+0x74, bytes([tools, bed]))
	pair.write(DERIVED+0x7e, int(mode in (3, 4, 5)), 1)
	pair.write(0x20001748, TOOL)
	pair.write(TOOL, 0, 1)
	pair.write(MIRROR+0x69, version, 1)
	pair.write(MIRROR+0x6a, 1, 1)
	pair.write(MIRROR+0x70, pack("<f", 0.88))
	pair.write(MIRROR+0x34c, IDENTITY)
	pair.write(MIRROR+0x370, version % 2, 1)
	pair.write(0x2000a758, IDENTITY)

	def update(m, *_):
		m.events.append(("kinematics", m.read(MOTION+0x12c), m.read(TOOL+0x10)))

	def select(m, tool, *_):
		m.events.append(("select", tool))

	pair.mock("update_kinematics", update)
	pair.mock("select_extruder", select)


def load(pair, rng):
	for version, mode, load_tools in product((*range(18), 255), (0, 3, 5), (0, 1)):
		prepare(pair, rng, version, mode, 2, version % 2)
		offset = pair.original.read(TOOL+12)
		steps = pair.original.read(TOOL+0x10)
		pair.call("settings_load", load_tools, limit=500000)
		require(pair.original.read(MIRROR+0x69, 1) == 16)
		require((b"Protocol version changed" in reports.output(pair.original)) == (version != 16))
		require(pair.original.events[-1][0] == "kinematics")
		if load_tools and version < 13:
			require(pair.original.read(MIRROR+290) == offset)
		if not load_tools:
			require(pair.original.read(TOOL+0x10) == steps)
	# Exercise the fallback matrix (first element is NaN), the reset path
	# (later NaN or invalid length), and a valid nonidentity transform.
	for index, value in ((0, float("nan")), (4, float("nan")), (4, float("inf")),
			(8, 0), (8, 0.83), (8, 0.85), (8, 1.14), (8, 1.15), (3, 0.1)):
		prepare(pair, rng)
		pair.write(MIRROR+0x34c+4*index, pack("<f", value))
		pair.call("settings_load", 0, limit=500000)
		if index == 0:
			require(pair.original.cpu.mem_read(MATRIX, 36) == IDENTITY)
			require(b"matrix reset" not in reports.output(pair.original))


def initialize(pair, rng):
	for marker, valid, version in product((0, 1, 255), (0, 1), (12, 16)):
		prepare(pair, rng, version)
		pair.write(MIRROR, marker, 1)
		data = pair.original.cpu.mem_read(MIRROR, 1100)
		pair.write(MIRROR+104, ((sum(data)-data[104]) & 255) ^ (not valid), 1)
		pair.call("settings_init", limit=500000)
		writes = [e[1] for e in pair.original.events if e[0] == "store"]
		require((0 in writes) == (marker != 1 or not valid))
		require((0x7d in writes) == (not valid))
		require((not writes) == (marker == 1 and valid and version == 16))
		require(pair.original.read(MIRROR, 1) == 1)


def edit(pair, rng):
	for kind, fields in product(range(5), (0, 0x200, 0x800, 0xa00, 0xe00, 0xa08, 0xe08)):
		prepare(pair, rng)
		pair.write(COMMAND, fields, 2)
		pair.write(COMMAND+0x58, kind, 1)
		pair.write(COMMAND+12, pack("<f", 18.5))
		pair.write(COMMAND+0x20, pack("<II", 0xfedcba98, 893))
		pair.call("m206_update", COMMAND, limit=500000)
		writes = [len(e[2]) for e in pair.original.events if e[:2] == ("store", 893)]
		present = (kind < 3 and fields & 0x400 or kind == 3 and fields & 8)
		require(writes == ([(1, 2, 4, 4)[kind]] if present else []))
		require(pair.original.events[-1] == ("select", 0))
	for address in (199, 200, 799, 800):
		prepare(pair, rng)
		pair.write(COMMAND, 0xe00, 2)
		pair.write(COMMAND+0x58, 0, 1)
		pair.write(COMMAND+0x20, pack("<II", 32, address))
		steps = pair.original.read(TOOL+0x10)
		pair.call("m206_update", COMMAND, limit=500000)
		require((pair.original.read(TOOL+0x10) != steps) == (200 <= address < 800))


def reset(pair, rng):
	for mode, tools, bed, enabled in product((0, 3, 5), (0, 1, 2, 3, 255), (0, 1, 2), (0, 32)):
		prepare(pair, rng, mode=mode, tools=tools, bed=bed)
		pair.write(FLAGS, enabled, 1)
		matrix_before = pair.original.read(MIRROR+0x34c, 36)
		mesh_before = pair.original.read(MIRROR+0x546, 100)
		for attempt in range(2):
			pair.call("factory_reset", limit=600000)
			events = pair.original.events
			addresses = [event[1] for event in events if event[0] == "store"]
			require(addresses.count(0x328) == 2, "Both probe defaults passes are required")
			require(pair.original.read(MIRROR+0x546, 100) == mesh_before)
			require(pair.original.read(MIRROR+0x34c, 36) == matrix_before)
			require(pair.original.cpu.mem_read(MATRIX, 36) == IDENTITY)
			require(not pair.original.read(FLAGS, 1) & 32)
			require(pair.original.read(0x20000cd0) == 115200)
			require(pair.original.read(0x20000ccc) == 360000)
			for axis in range(3):
				require(pair.original.read(MOTION+0x194+8*axis) == pair.original.read(CONFIG+0x80+4*axis))
				require(pair.original.read(MOTION+0x198+8*axis) == pair.original.read(CONFIG+0x8c+4*axis))
			require(b"Configuration reset to defaults." in reports.output(pair.original))
			require(any(event[:2] == ("select", 0) for event in events))
			if tools and tools < 128:
				require(pair.original.read(TOOL+0x10) == pair.original.read(CONFIG+0x18))
			if attempt:
				require(0x68 not in addresses, "No extra checksum write on the second reset")


def verify(pair):
	with pair.intercept("buffer_write"):
		verify_calls(pair)


def verify_calls(pair):
	rng = Random(0x35cf4)
	prepare(pair, rng)
	for flag, requested in product((0, 32, 255), (0, 1)):
		pair.write(FLAGS, flag, 1)
		pair.call("set_autolevel", requested)
		require((b"Autoleveling" in reports.output(pair.original)) == (bool(flag & 32) != requested))
	for bed, control, gain in product((0, 1, 2), (0, 1, 2), (0.0, -0.0, 0.88, 1.0, 30.0, -0.25)):
		pair.write(CONFIG+0x75, bed, 1)
		pair.write(BED+3, control, 1)
		pair.write(BED+0x20, pack("<f", gain))
		pair.call("bed_integral_limits")
	for gain, result in ((0x7f800001, 0x7f800001), (0x05000000, 0x7f800000)):
		pair.write(CONFIG+0x75, 1, 1)
		pair.write(BED+3, 1, 1)
		pair.write(BED+0x18, bytes([160, 160]))
		pair.write(BED+0x20, gain)
		pair.call("bed_integral_limits")
		require(all(pair.original.read(BED+i) == result for i in (0x2c, 0x30)))
	with pair.intercept("update_kinematics", "select_extruder", "nv_read", "nv_write"):
		load(pair, rng)
		initialize(pair, rng)
		edit(pair, rng)
		reset(pair, rng)
