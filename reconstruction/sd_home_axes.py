"""Verify the Delta homing caller, command coordinates and queue results."""
from itertools import product
from random import Random
from struct import pack

from machine import require
from sd_home_delta import (ALL, CALLS, DERIVED, ENABLE, FLAGS, HOME, MOTION, PLANNED, STATE,
	fixture, moves, services, triple)
from sd_position import CURRENT, floating
from sd_scan import text

ROTATION, DEST, FEED = 0x2000cd0c, MOTION+0x9c, MOTION+0x1ac
QUEUES = ("delta_queue", "survey_move")
UNCHANGED = 999999
IDENTITY = (1, 0, 0, 0, 1, 0, 0, 0, 1)
TURN = (0, 1, 0, -1, 0, 0, 0, 0, 1)


def queue(pair, accept):
	def submit(m, kind, args):
		destination = triple(m, DEST)
		m.events.append((kind, *args, destination, m.read(FEED), triple(m, CURRENT)))
		if accept or kind == "survey":
			m.write(PLANNED, pack("<3i", *destination))
		return accept

	def delta(m, check, optimize, soft, _):
		return submit(m, "delta", (check, optimize, soft))

	def survey(m, check, optimize, *_):
		submit(m, "survey", (check, optimize))

	pair.mock("delta_queue", delta)
	pair.mock("survey_move", survey)


def setup(pair, enabled, mode, accept, initial, feed, height, matrix=IDENTITY):
	m = fixture(pair, enabled >> 1, enabled & 1)
	pair.write(FLAGS, m.read(FLAGS, 1) | ((enabled & 1) << 5), 1)
	pair.write(STATE, 0x44, 1)
	pair.write(ENABLE, initial)
	pair.write(DERIVED+0x7e, mode, 1)
	pair.write(MOTION+0x1a4, floating(height))
	pair.write(MOTION+0x11c, 20)
	pair.write(MOTION+0xc4, floating(feed))
	pair.write(ROTATION, pack("<9f", *matrix))
	pair.write(FEED, floating(42))
	pair.write(DEST+12, 0xff112233)
	pair.write(CURRENT, pack("<3f", 4, -2, 17))
	queue(pair, accept)
	return m


def joined(pair):
	for axes, enabled, mode, accept, initial in product(((0, 0, 0), (1, 0, 0), (0, 1, 1), (-1, 2, 7)),
			range(4), (0, 1, 2), (0, 1), (ALL, b"\0\1\1", b"\1\2\1", b"\1\1\0")):
		m = setup(pair, enabled, mode, accept, initial, 60, 200, TURN)
		services(pair)
		# A Cortex-M3 write hook on the predicated feed store at 0x175a6
		# can skip the r2 assignment at 0x175b2 in Unicorn 2.1.4.
		# Capture the feed, coordinates and all arguments at queue entry.
		pair.call("home_axes", *axes, limit=1200000)
		message = text(m)
		require((b"Hardware setup inconsistent" in message) == (initial != ALL))
		require((b"RequestPause:" in message) == (initial != ALL))
		require((b"Warning:" in message) == (mode == 1 and not accept))
		require((b"Autoleveling enabled" in message) == bool(enabled & 1))
		require(m.read(FLAGS, 1) & 32 == (enabled & 1)*32)
		require(m.read(STATE, 1) == 0x44+int(initial == ALL))
		require(len(moves(m)) == (5 if initial == ALL else 2) and m.read(HOME, 1) == 0x93)
		require(triple(m, DEST) == (0, 0, 15800) and m.read(DEST+12) == 0xff112233)
		require(m.read(FEED) == floating(60))
		require(b"X:0.00 Y:0.00 Z:" in message)
		events = [e for e in m.events if e[0] in ("delta", "survey")]
		require(len(events) == 1)
		require(events[0][:-3] == (("delta", 0, 1, 1) if mode == 1 else ("survey", 0, 1)))


def isolated(pair, rng):
	def home(m, *_):
		require(not m.read(FLAGS, 1) & 32 and m.read(STATE, 1) & 1)
		m.events.append(("home",))
		m.write(MOTION+0x1c0, pack("<3f", -0.5, 0.125, -0.375))
		m.write(0x20001cd4, floating(1.25))

	with pair.intercept("home_delta"):
		for height, feed, mode, enabled in product((200, -2.25, UNCHANGED+2.5), (0, 60, UNCHANGED),
				(0, 1), (0, 1)):
			m = setup(pair, enabled, mode, 1, ALL, feed, height)
			pair.mock("home_delta", home)
			pair.call("home_axes", 1, 1, 1)
			prior = ((450 if mode == 1 else 430)/80 - 3) if enabled else 17
			z = prior if height == UNCHANGED+2.5 else height-2.5
			require(triple(m, DEST) == (-40, 10, int((z+0.875)*80)))
			require(m.read(FEED) == floating(42 if feed == UNCHANGED else feed))

		for i in range(120):
			m = setup(pair, i % 4, i % 3, 1, ALL, 60, 200)
			pair.mock("home_delta", home)
			pair.write(MOTION+0x1a4, rng.getrandbits(32))
			pair.write(MOTION+0xc4, rng.getrandbits(32))
			pair.write(MOTION+0x3c, rng.randbytes(12))
			pair.write(0x20002020, i % 2, 1)
			pair.call("home_axes", 0, 0, 0, limit=1500000)
			require(("home",) in m.events)


def verify(pair):
	with pair.intercept(*CALLS, *QUEUES):
		hooks = [(m, m.trace_writes(PLANNED, FEED-PLANNED)) for m in pair.machines]
		try:
			joined(pair)
		finally:
			for m, hook in hooks:
				m.cpu.hook_del(hook)
		isolated(pair, Random(0x17484))
