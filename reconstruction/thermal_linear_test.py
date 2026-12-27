"""Check linear, paired-axis and probe moves from synthetic queue records."""
from itertools import product
from random import Random
from struct import pack

from machine import require
import thermal_delta_test as queue
import thermal_endstop_test as ends
from thermal_step_pins_test import CONFIG, FLAGS, PENDING, STEP, inputs
from unicorn import UC_HOOK_MEM_READ

LINEAR = "step_linear_queue"
GEOMETRIES = (0, 1, 2, 3, 8, 9, 10)


def advance(pair, masked=1):
	return queue.advance(pair, LINEAR, masked)


def directions(pair):
	for i, (geometry, direction, mirrors) in enumerate(product(
			GEOMETRIES, (0, 1, 2, 4, 0x10, 0x20, 0x40, 0x70, 0x71, 0x72, 0x74, 0x77, 0x80, 0xff), (0, 1))):
		move = queue.setup(pair, geometry, i % 8, direction=direction, segments=0)
		pair.write(move, mirrors)
		pair.write(move+0xc, i % 4)
		pair.write(CONFIG+0x121, bytes([mirrors]*3))
		pair.write(queue.FAN, mirrors, 1)
		require(advance(pair, i & 1) == 8523)
		require(pair.original.read(queue.TOTAL) == pair.original.read(move+0x18+4*(i % 4)))
		require(pair.original.read(queue.ACTIVE, 1) == 1)
		require(pair.original.read(queue.MOVE) == move)
		require(pair.original.read(queue.PROGRESS) == 0 and pair.original.read(queue.ELAPSED) == 0)


def limits(pair):
	for i, (geometry, direction, switches) in enumerate(product(
			GEOMETRIES, (0x70, 0x77, 0x74, 0x73), (0, 1, 2, 4, 8, 16, 32, 63, 128, 255))):
		move = queue.setup(pair, geometry, direction=direction, segments=0, flags=16)
		queue.activate(pair, move)
		ends.contacts(pair, geometry, switches)
		advance(pair)
		if geometry == 0:
			mask = sum(16 << a for a in range(3) if switches & (1 << (2*a+((direction >> a) & 1))))
			require(pair.original.read(move+0x10) == direction & ~mask)
		if switches == 63:
			require(pair.original.read(queue.COUNT) == 0)
			require(pair.original.read(move+0x194) == 7)
	for flags, enable, probing, source, direction in product((0, 16), (0, 1, 2), (0, 1),
			(0, 16, 32, 128), (0x40, 0x44, 0x77)):
		move = queue.setup(pair, 8, direction=direction, flags=flags, segments=0)
		queue.activate(pair, move)
		ends.contacts(pair, 8, source, enabled=47 if source == 128 else 63, probe=enable, probing=probing)
		advance(pair)
		probe_hit = enable == 1 and probing and direction == 0x40 and source in (16, 128)
		z_max = flags and direction & 0x44 == 0x44 and source == 32
		require(pair.original.read(ends.HIT) == (8 if probe_hit or z_max else queue.MAX))


def paired_steps(pair):
	for i, (geometry, a, b, mirror) in enumerate(product((1, 2, 8, 9, 10),
			(-128, -2, -1, 0, 1, 2, 127), (-128, -2, -1, 0, 1, 2, 127), (0, 1))):
		move = queue.setup(pair, geometry, direction=0x70, segments=0)
		queue.activate(pair, move)
		pair.write(move+0x18, bytes(16))
		pair.write(FLAGS+8, pack("<bb", a, b))
		pair.write(CONFIG+0x121, bytes([mirror]*3))
		advance(pair, i & 1)
		for j, v in enumerate((a, b)):
			require(pair.original.read(FLAGS+8+j, 1) == ((v + (2 if v < -1 else -2 if v > 1 else 0)) & 255))


def trajectories(pair):
	for i, (geometry, mirror, count) in enumerate(product(GEOMETRIES, (0, 1), (1, 2))):
		move = queue.setup(pair, geometry, head=7, count=count, segments=0)
		pair.write(CONFIG+0x121, bytes([mirror]*3))
		pair.write(queue.WIDTH, i % 3)
		pair.write(PENDING, 65535 if mirror else 0, 2)
		inputs(pair, i % 8)
		advance(pair)
		pulses = [0]*3
		for step in range(8):
			advance(pair)
			for axis in range(3):
				pulses[axis] += pair.original.events.count(("write", STEP[axis], 4, 1))
			require(pair.original.read(move+0x194) == 7-step)
		if geometry == 0 and not mirror:
			require(pulses == [8, 4, 1])
		require(pair.original.read(queue.HEAD) == 0 and pair.original.read(queue.COUNT) == count-1)
		require(pair.original.read(PENDING, 2) == 0)


def varied(pair):
	rng = Random(0x21528)
	for i in range(640):
		mode = rng.choice(GEOMETRIES)
		move = queue.setup(pair, mode, i % 8, i % 8 + 1, rng.randrange(256), rng.choice((0, 16)),
			rng.choice((1, 2, 4, 17)), rng.choice(queue.RATES), 0)
		pair.write(CONFIG+0x121, bytes(rng.randrange(2) for _ in range(3)))
		pair.write(CONFIG+0x76, rng.randbytes(4))
		pair.write(queue.WIDTH, rng.choice((0, 1, 2, queue.MAX)))
		pair.write(move+0xc, i % 4)
		pair.write(move+0x18, rng.randbytes(32))
		pair.write(move+0x184, rng.getrandbits(32))
		pair.write(FLAGS+8, rng.randbytes(2))
		pair.write(PENDING, i % 2, 2)
		ends.contacts(pair, mode, rng.randrange(256), enabled=rng.randrange(64), probe=1, probing=i % 2)
		advance(pair)
		pair.write(queue.REPEAT, 4)
		advance(pair, i & 1)


def geometry_change(pair):
	# 0x21f74 requires a change between selection of XY and the
	# repeated coupling test. No axis error crosses zero in this case.
	move = queue.setup(pair, 1, segments=0)
	queue.activate(pair, move)
	pair.write(move+0x18, bytes(16))
	pair.write(FLAGS+8, b"\x02\x02")
	hooks = []
	try:
		for m in pair.machines:
			def change(cpu, kind, addr, size, value, count):
				count[0] += 1
				if count[0] == 3:
					cpu.mem_write(CONFIG+4, b"\x08")
			hooks.append((m, m.cpu.hook_add(UC_HOOK_MEM_READ, change, [0], CONFIG+4, CONFIG+4)))
			m.cpu.ctl_flush_tb()
		advance(pair)
		require(pair.original.read(CONFIG+4, 1) == 8 and pair.original.read(FLAGS+8, 2) == 0)
	finally:
		for m, hook in hooks:
			m.cpu.hook_del(hook)
			m.cpu.ctl_flush_tb()


def check_linear(pair):
	queue.waiting(pair, LINEAR)
	queue.ramp_cases(pair, LINEAR)
	directions(pair)
	limits(pair)
	paired_steps(pair)
	trajectories(pair)
	varied(pair)


def verify(pair):
	with pair.intercept("buffer_write"):
		check_linear(pair)
	with queue.observe(pair):
		check_linear(pair)
		geometry_change(pair)
