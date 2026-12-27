"""Motion in machine coordinates and M402 with simulated planner outcomes."""
from itertools import product
from random import Random
from struct import pack

from bed import FLAGS, MOTION, floats
from configuration import CONFIG, DERIVED
from machine import require
from reload import TOOL
import reports
from travel import CURRENT, DEST, FEED, PLANNED, SAVED, UNCHANGED, fixture, planner

STORED = MOTION+0x1d4


def unrotated(pair, rng):
	fixture(pair, rng)
	initial = bytes(pair.original.cpu.mem_read(MOTION, 0x200))
	for mask, delta, result, correction in product(range(32), (0, 1, 2), (0, 1), (0, 32)):
		pair.write(MOTION, initial)
		pair.write(FLAGS, correction, 1)
		pair.write(DERIVED+0x7e, delta, 1)
		pair.write(DEST, pack("<4I", 1, 2, 3, 4))
		goal = [0.09, -0.5, 1.99, -10.125, 68.5]
		args = [value if mask & 1 << i else UNCHANGED for i, value in enumerate(goal)]
		planner(pair, result)
		ok = pair.call("move_to", *floats(*args), results=1)
		m = pair.original
		require(ok == int(delta != 1 or result))
		event = m.events[0]
		require(event[:4] == (("delta", 0, 1, 0) if delta == 1 else ("linear", 0, 1, None)))
		for i in range(4):
			if not mask & 1 << i:
				require(m.read(DEST+4*i) == i+1)
		if not ok:
			require(b"moveTo / queueDeltaMove" in reports.output(m))
			require(m.cpu.mem_read(CURRENT, 12) == initial[0xd8:0xe4])


def restore(pair, rng):
	fixture(pair, rng)
	initial = bytes(pair.original.cpu.mem_read(MOTION, 0x200))
	for mask, delta, saved_feed, feed, outcome in product(range(16), (0, 1),
			(-1, 0, 26.5), (UNCHANGED, 0, 125), (0, 1)):
		pair.write(MOTION, initial)
		pair.write(FLAGS, bytes([32, 0, 0, 0]))
		pair.write(DERIVED+0x7e, delta, 1)
		pair.write(STORED, pack("<5f", 15.75, -5.5, 150, 21.25, saved_feed))
		pair.write(DEST+12, 14400)
		planner(pair, outcome)
		args = [(mask >> i) & 1 for i in range(4)]
		pair.call("restore_coordinates", *args, *floats(feed))
		m = pair.original
		if saved_feed < 0:
			require(not m.events and m.read(FEED) == floats(13.75)[0])
			continue
		require(m.read(FEED) == floats(saved_feed)[0])
		require(m.events[0][-1] == floats(feed if feed != UNCHANGED else 13.75)[0])
		require(m.events[0][:4] == (("delta", 0, 1, 1) if delta else ("linear", 0, 1, None)))
		for i in range(3):
			if not mask & 7 or args[i]:
				require(m.read(SAVED+4*i) == m.read(STORED+4*i))
		require(m.read(DEST+12) == (7798 if args[3] else 14400))
	for minimum, current, flag, debug, value in product((30, 30.001, 175), (20, 175, 200),
			(0, 128), (0, 8), (0, 1.25, UNCHANGED)):
		pair.write(MOTION, initial)
		pair.write(CONFIG+0x60, pack("<f", minimum))
		pair.write(TOOL+0x38, pack("<f", current))
		pair.write(FLAGS, bytes([0, flag, 0, debug]))
		pair.write(STORED, pack("<5f", UNCHANGED, -8, 24.5, value, 35))
		pair.write(PLANNED+12, 658)
		pair.write(DEST+12, 715)
		pair.call("restore_coordinates", 0, 0, 0, 1, *floats(23))
		allowed = not debug and (minimum <= 30 or minimum < current or flag)
		expect = int(367*value) if value != UNCHANGED and allowed else 715
		require(pair.original.read(DEST+12) == expect)


def verify(pair):
	with pair.intercept("buffer_write", "delta_queue", "survey_move"):
		rng = Random(0x15a60)
		unrotated(pair, rng)
		restore(pair, rng)
