"""Exercise motion requests with controlled planner results and tool scripts."""
from itertools import product
from random import Random
from struct import pack

from bed import FLAGS, MOTION, floats, setup
from configuration import CONFIG, DERIVED
from machine import require
from reload import TOOL
import reports

ACTIVE = 0x20001748
SAVED = MOTION + 0xe4
CURRENT = MOTION + 0xd8
PLANNED = MOTION + 0x8c
DEST = MOTION + 0x9c
FEED = MOTION + 0x1ac
UNCHANGED = 999999.0
ERROR = 0x20000800


def fixture(pair, rng):
	setup(pair, rng)
	pair.write(ACTIVE, TOOL)
	pair.write(CONFIG+0x74, 1, 1)
	pair.write(CONFIG+0x60, pack("<f", 175))
	pair.write(DERIVED+0x94, pack("<f", 0.125))
	pair.write(MOTION+0x1a4, pack("<f", 200))
	pair.write(MOTION+0x144, pack("<f", 10000))
	pair.write(MOTION+0xc4, pack("<f", 5))
	pair.write(MOTION+0x38, pack("<f", 367))
	pair.write(MOTION+0x48, pack("<f", 1/367))
	pair.write(MOTION+0xf0, pack("<3f", 1.25, -2.0, 0.17))
	pair.write(MOTION+0x108, 0, 1)
	pair.write(FLAGS, bytes(4))
	pair.write(PLANNED+12, 14400)
	pair.write(CURRENT, pack("<3f", 1, -22.5, 147.25))
	pair.write(SAVED, pack("<3f", 2, 10, 125))
	pair.write(FEED, pack("<fii", 13.75, 100, 105))
	pair.write(ERROR, b"bad position\0")
	pair.write(0x2000288e, 0, 1)
	for index in range(3):
		address = TOOL + index*0x9c
		pair.write(address, pack("<I3i4f", index, 10*index, -17*index, -32*index, 367.5+index,
			30, 55, 1420.75))
		pair.write(address+0x33, 1, 1)
		pair.write(address+0x38, pack("<f", 195))
		pair.write(address+0x48, bytes((224, 10)))
		pair.write(address+0x50, pack("<f", 0.94))
		pair.write(address+0x88, pack("<II", 0x20000900+8*index, 0x20000a00+8*index))
		pair.write(address+0x94, pack("<f", 1.75 if index else 0))


def rates(pair, rng):
	fixture(pair, rng)
	for percent in (-2147483648, -1, 0, 24, 25, 26, 80, 199, 200, 201, 499, 500, 501, 2147483647):
		for old in (25, 100, 137, 500):
			pair.write(FEED, pack("<fi", 123.45, old))
			pair.call("set_speed", percent)
			require(pair.original.read(FEED+4) == min(500, max(25, percent)))
		for diameter in (0, -0.0, -1, 1.75, 2.85, 3.0):
			pair.write(TOOL+0x94, pack("<f", diameter))
			pair.call("set_flow", percent)
			require(pair.original.read(FEED+8) == min(200, max(25, percent)))
	for inch, axis in product((0, 1), range(3)):
		pair.write(MOTION+0x108, inch, 1)
		for value in (-1000, -0.001, 0, 12.35, 198.125, float("inf"), float("-inf"), float("nan")):
			pair.write(CURRENT, pack("<3f", 13, -17.5, 400.25))
			pair.write(CURRENT+4*axis, pack("<f", value))
			pair.call("report_position", ERROR)
			require((b"bad position" in reports.output(pair.original)) == (not -1e6 < value < 1e6))


def boundaries(pair, rng):
	fixture(pair, rng)
	for mode, bypass, command, matrix in product((0, 3, 5), (0, 32), (0, 34), (0, 32)):
		pair.write(CONFIG+4, mode, 1)
		pair.write(FLAGS, bytes((matrix, bypass)))
		pair.write(0x2000288e, command, 1)
		for x, y in ((0, 0), (60, 80), (-100, 0), (100, 0.1), (99, 99)):
			for z in (-300.01, -300, -0.01, 0, 200.125, 200.1749, 200.1751):
				result = pair.call("position_allowed", *floats(x, y, z), results=1)
				inside = (-300 if command == 34 else 0) <= z <= 200.175 and x*x + y*y <= 10000
				require(result == int(mode != 3 or bool(bypass) or inside), mode, bypass, command, x, y, z)


def planner(pair, outcome):
	def send(m, kind, check, optimize, limit):
		m.events.append((kind, check, optimize, limit, bytes(m.cpu.mem_read(DEST, 16)), m.read(FEED)))
		return outcome
	pair.mock("delta_queue", lambda m, check, optimize, limit, _: send(m, "delta", check, optimize, limit))
	pair.mock("survey_move", lambda m, check, optimize, *_: send(m, "linear", check, optimize, None))
	pair.mock("wait_motion", lambda m, *_: m.events.append(("wait",)))
	pair.mock("ascii_command", lambda m, address, *_: m.events.append(("script", address)))


def requests(pair, rng):
	fixture(pair, rng)
	for delta, outcome, rotation, optimize in product((0, 1), repeat=4):
		planner(pair, outcome)
		pair.write(DERIVED+0x7e, delta, 1)
		pair.write(FLAGS, rotation*32, 1)
		for mask in range(32):
			values = (-1.75, 0.25, 80.125, -17.4, 33.25)
			args = [v if mask & 1 << i else UNCHANGED for i, v in enumerate(values)]
			pair.write(DEST+12, 0x1234)
			result = pair.call("move_to_real", *floats(*args), optimize, results=1)
			require(result == (outcome if delta else 1))
			require(pair.original.events[0][:3] == ("delta" if delta else "linear", 0, optimize))
			require((pair.original.read(DEST+12) == 0x1234) == (not mask & 8))
	for minimum, measured, override, debug in product((30.0, 30.000002, 175), (20, 175, 176), (0, 128), (0, 8)):
		pair.write(CONFIG+0x60, pack("<f", minimum))
		pair.write(TOOL+0x38, pack("<f", measured))
		pair.write(FLAGS+1, override, 1)
		pair.write(FLAGS+3, debug, 1)
		pair.write(DEST+12, 0x1234)
		pair.call("move_to_real", *floats(0, 0, 10, 1, 22), 1, results=1)
		allowed = not debug and (minimum <= 30 or minimum < measured or override)
		require(pair.original.read(DEST+12) == (367 if allowed else 0x1234))
	for z, count, wait, optimize in product((-12000, 0, 20, 20000), (0, 1), (0, 1), (0, 1)):
		pair.write(SAVED, pack("<3f", 2, 10, 125))
		pair.write(CONFIG+0x74, count, 1)
		pair.call("relative_move", 5, -12, z, 112, *floats(8), wait, optimize)
		require((("wait",) in pair.original.events) == bool(wait and z in (0, 20)))


def tools(pair, rng):
	fixture(pair, rng)
	planner(pair, 1)
	for count, old, target, homed, gain in product((0, 1, 2, 3, 255), (0, 1), (0, 1, 2, 3, 255),
			(0, 1), (0, 0.75, -0.25)):
		pair.write(ACTIVE, TOOL+old*0x9c)
		pair.write(CONFIG+0x74, count, 1)
		pair.write(FLAGS+1, homed, 1)
		for index in range(3):
			pair.write(TOOL+index*0x9c+0x50, pack("<f", gain))
		before = pair.original.read(FEED)
		pair.call("select_extruder", target)
		events = pair.original.events
		if count in (0, 255):
			require(not events)
			continue
		index = target if target < count else 0
		require(pair.original.read(ACTIVE) == TOOL+index*0x9c)
		scripts = [event[1] for event in events if event[0] == "script"]
		require(scripts == ([0x20000a00+old*8, 0x20000900+index*8] if count > 1 and index != old else []))
		require(sum(event[0] == "delta" for event in events) == homed*(1+(index > old)))
		if not homed or index <= old:
			require(pair.original.read(FEED) == before)


def verify(pair):
	with pair.intercept("buffer_write"):
		verify_calls(pair)


def verify_calls(pair):
	rng = Random(0x2f9d8)
	rates(pair, rng)
	boundaries(pair, rng)
	with pair.intercept("delta_queue", "survey_move", "wait_motion", "ascii_command"):
		requests(pair, rng)
		tools(pair, rng)
