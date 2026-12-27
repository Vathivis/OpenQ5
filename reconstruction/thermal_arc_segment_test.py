"""Check arc interpolation, service cadence and motion conversion on synthetic inputs."""
from itertools import product
from math import cos, pi, sin
from random import Random
from struct import pack

from machine import require
import reports
import thermal_periodic_test as periodic
from thermal_remainder_test import bits, number
from unicorn import arm_const as arm

START, TARGET, OFFSET = 0x20003700, 0x20003720, 0x20003740
MOTION, CONFIG, DERIVED = 0x20001f18, 0x2000a448, 0x2000a5a4
DEST, PLANNED, FEED, CURRENT = MOTION+0x9c, MOTION+0x8c, MOTION+0x1ac, MOTION+0xd8
SENTINEL = bits(999999)
SERVICES = ("receive_commands", "periodic_service", "move_to_real")
BACKEND = ("delta_queue", "survey_move", "receive_commands", "buffer_write", *periodic.SERVICES)


def geometry(pair, start, target, center, feed, first=1200, last=1500):
	pair.write(START, pack("<3f", *start))
	pair.write(TARGET, pack("<4f", *target))
	pair.write(OFFSET, pack("<2f", *center))
	pair.write(FEED, bits(feed))
	pair.write(PLANNED+12, first & 0xffffffff)
	pair.write(DEST+12, last & 0xffffffff)
	pair.write(MOTION+0x48, bits(0.01))


def capture(pair, accept=1):
	def move(m, x, y, z, e):
		sp = m.cpu.reg_read(arm.UC_ARM_REG_SP)
		require(z == SENTINEL and m.read(sp) == SENTINEL and m.read(sp+4) == 1)
		m.events.append(("move", x, y, e))
		return accept
	pair.mock("move_to_real", move)
	pair.mock("periodic_service", lambda m, *_: m.events.append(("service",)))
	pair.mock("receive_commands", lambda m, *_: m.events.append(("receive",)))


def execute(pair, radius, clockwise):
	pair.call("arc_segments", START, TARGET, OFFSET, bits(radius), clockwise, limit=5000000)


def isolated(pair):
	pair.reset()
	feeds = (0, 60, number(0x42700001), 80, 180, 181, 1000)
	for i, (radius, feed, clockwise) in enumerate(product((0.0, 0.0001, 0.01, 1, 5, 17), feeds, (0, 1))):
		# Coincident endpoints request a full turn.
		geometry(pair, (radius, 0, 15), (radius, 0, 88, -3.25), (-radius, 0), feed)
		capture(pair, i & 1)
		execute(pair, radius, clockwise)
		events = pair.original.events
		moves = [e for e in events if e[0] == "move"]
		if radius <= 0.0001:
			require(not events)
			continue
		require(moves[-1] == ("move", bits(radius), bits(0), bits(-3.25)))
		if feed <= 60:
			require(len(moves) == max(1, int(2*pi*radius)))
		# Each exact rotation at element 26 restarts the service counter.
		order = []
		for j in range(len(moves)-1):
			if (j % 26) % 4 == 0:
				order.extend(("receive", "service"))
			order.append("move")
		require([e[0] for e in events] == order + ["move"])

	# Segment count is floored, narrowed to 16 bits, then raised to one.
	for length in (0.00099, 0.00101, 0.99, 1.0, 1.99, 2.01, 25.25, 26.25, 27.25, 52.25, 53.25,
			65536.25, 65537.25, 65538.25):
		geometry(pair, (1, 0, 1), (0, 1, 2, 20), (-1, 0), 1)
		capture(pair)
		execute(pair, length / (pi / 2), 0)
		count = sum(e[0] == "move" for e in pair.original.events)
		require(count == (0 if length < 0.001 else max(1, int(length) & 65535)), length, count)
	for sweep, clockwise in product((-0.01, -0.000002, -0.0000005, 0, 0.000005, 0.00002, 0.01), (0, 1, 2)):
		geometry(pair, (1, 0, 1), (cos(sweep), sin(sweep), -12, 20), (-1, 0), 100)
		capture(pair, 0)
		execute(pair, 4, clockwise)

	rng = Random(0x20634)
	for i in range(96):
		radius = rng.uniform(0.1, 22)
		x, y, a, b = [rng.uniform(-5, 5) for _ in range(4)]
		offset = radius*cos(a), radius*sin(a)
		start = x-offset[0], y-offset[1], 10
		target = x+radius*cos(b), y+radius*sin(b), 30, rng.uniform(-20, 20)
		geometry(pair, start, target, offset, rng.choice(feeds), rng.getrandbits(32), rng.getrandbits(32))
		capture(pair, i & 1)
		execute(pair, radius, rng.randrange(2))


def backend(pair, delta, accepted, rotate=0, cold=0):
	pair.write(DERIVED+0x7e, delta, 1)
	pair.write(MOTION+0x10c, rotate*32, 1)
	pair.write(0x2000cd0c, pack("<9f", 0, -1, 0, 1, 0, 0, 0, 0, 1))
	pair.write(MOTION+0x2c, pack("<4f", 80, 80, 400, 100))
	pair.write(CURRENT+8, bits(10))
	pair.write(CONFIG+0x60, bits(170 if cold else 0))
	pair.write(0x20001748, 0x20001324)
	pair.write(0x20001324+0x38, bits(20))

	def enqueue(m, check, optimize, soft, _):
		require(check == 0 and optimize == 1 and (not delta or soft == 1))
		m.events.append(("queue", *(m.read(DEST+4*j) for j in range(4))))
		if accepted:
			m.write(PLANNED, bytes(m.cpu.mem_read(DEST, 16)))
		return accepted

	pair.mock("delta_queue" if delta else "survey_move", enqueue)
	pair.mock("receive_commands", lambda m, *_: m.events.append(("receive",)))


def integration(pair):
	for delta, rotate, cold, accepted in product((0, 1), repeat=4):
		pair.reset()
		reports.configure(pair, True)
		geometry(pair, (4, 0, 10), (0, 4, 30, 20), (-4, 0), 40)
		backend(pair, delta, accepted, rotate, cold)
		execute(pair, 4, 0)
		m = pair.original
		points = [e for e in m.events if e[0] == "queue"]
		require(len(points) == 6 and m.read(CURRENT+8) == bits(10))
		require(points[-1] == ("queue", 320 if rotate else 0, 0 if rotate else 320, 4000, 1500 if cold else 2000))
		require(m.read(periodic.COUNT, 1) == 2)
		require(reports.output(m).count(b"queueDeltaMove returns error") == (6 if delta and not accepted else 0))

	# Exercise one heater service during an arc through the actual periodic path.
	periodic.setup(pair, 1, 1)
	geometry(pair, (4, 0, 10), (0, 4, 10, 15), (-4, 0), 30)
	backend(pair, 1, 1)
	pair.write(periodic.DUE, 1, 1)
	pair.write(periodic.REPORTS, 2, 1)
	execute(pair, 4, 0)
	require(pair.original.read(periodic.DUE, 1) == 0 and pair.original.read(periodic.REPORTS, 1) == 1)
	require(any(e[0] == "transfer_poll" for e in pair.original.events))


def verify(pair):
	with pair.intercept(*SERVICES):
		isolated(pair)
	with pair.intercept(*BACKEND):
		integration(pair)
