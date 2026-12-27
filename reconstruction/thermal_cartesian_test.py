"""Check the direct, mesh-corrected and split Cartesian queue paths."""
from itertools import product
from random import Random
from struct import pack

from machine import SP, require
from thermal_delta_test import CONFIG, COUNT, HEAD, slot
from thermal_planner_test import MASK, TAIL, TOOL, prepare, record
from thermal_remainder_test import bits

MOTION = 0x20001f18
DERIVED = 0x2000a5a4
PLANNED, DEST, FLAGS, CORRECTION = MOTION+0x8c, MOTION+0x9c, MOTION+0x10c, MOTION+0x11c
COOLDOWN, GROUP, FAN = 0x20000cd4, 0x20002021, 0x2000202a
FRACTION, SCALE, FEED, FILAMENT = 0x2000203c, 0x20002040, 0x200020c4, 0x200020e8
CORRECTED, SURVEY = "corrected_move", "survey_move"
CALLBACKS = ("receive_commands", "periodic_service")


def setup(pair, geometry=0, head=0, count=0, mesh=False, feed=50, scale=1, fraction=0, override=0,
		start=(0, 0, 0, 0), steps=(80, 80, 80, 80), pattern=0xa7):
	prepare(pair, head, count, geometry, 20, 1, 5)
	pair.write(slot(0), bytes([pattern])*0xcc0)
	for i in range(count):
		record(pair, head+i, ticks=100000)
	pair.write(COOLDOWN, 0)
	pair.write(GROUP, 254, 1)
	pair.write(FAN, 103, 1)
	pair.write(FLAGS, bytes((1, 0, 0, 0, 0x8b, override)))
	pair.write(CORRECTION, 103)
	pair.write(FEED, bits(feed))
	pair.write(FILAMENT, bits(123.25))
	pair.write(FRACTION, bits(fraction))
	pair.write(SCALE, bits(scale))
	pair.write(MOTION, pack("<2I8iB", 0, 0, 1000, 2000, 900, -1800, 1100, -2200, 80, 800, mesh))
	pair.write(0x20009f6e, pack("<25i", *(i*7-70 for i in range(25))))
	pair.write(MOTION+0x2c, pack("<8f", *steps, *(1/s for s in steps)))
	pair.write(MOTION+0x6c, pack("<8I", 80000, 64000, 42000, 53000, 120000, 90000, 55000, 34000))
	pair.write(MOTION+0xac, pack("<4f", 200, 200, 100, 25))
	pair.write(MOTION+0x174, pack("<2f", 5, 0.5))
	pair.write(PLANNED, pack("<4i", *start))
	pair.write(DERIVED+12, bytes(6))
	pair.write(DERIVED+0x7e, 0, 1)
	for offset in (64, 72, 160):
		pair.write(SP-offset, 0)


def execute(pair, name, target, check=0, optimize=0, masked=0):
	pair.write(DEST, pack("<4i", *target))
	pair.call(name, check, optimize, masked=masked, limit=5000000)
	require(pair.original.cpu.reg_read(MASK) == 0)
	require(pair.original.read(CORRECTION) == 0)
	require(pair.original.read(DEST, 16) == pair.original.read(PLANNED, 16))


def stack_input(pair):
	# A mixed geometry leaves the fifth distance in the original frame.
	for name, offset in ((CORRECTED, 64), (SURVEY, 72)):
		for geometry, stale in product((0, 3), (0, 250, 1000, -500)):
			setup(pair, geometry)
			pair.write(SP-offset, bits(stale))
			execute(pair, name, (800, 0, 0, 0))
			expected = max(5250, int(stale*262.5)) if geometry == 3 else 5250
			require(pair.original.read(slot(0)+0x178) == expected)
	for x, stale in product((100, 800, 900, 1700, 2900), (-10, 0, 500, 1000)):
		setup(pair, geometry=3, mesh=True)
		pair.write(SP-160, bits(stale))
		execute(pair, SURVEY, (x, 0, 15, 0), 0, 1)


def direct(pair):
	targets = ((0, 0, 0, 0), (1, 0, 0, 0), (-800, 0, 0, 0), (0, 240, 0, 0),
		(0, -900, 0, 0), (0, 0, 120, 0), (0, 0, -120, 0), (0, 0, 0, 320), (0, 0, 0, -80),
		(50, -50, 0, 0), (60, 60, 60, 0), (90, 90, 90, 90), (200, 15, -130, 6),
		(-10, 40, 0, -50), (-225, 175, 3, 2), (125, 250, -90, 1))
	for i, (name, geometry, check, optimize, target) in enumerate(product(
			(CORRECTED, SURVEY), (0, 1, 3, 9), (0, 1), (0, 1), targets)):
		head = i % 8
		setup(pair, geometry, head)
		execute(pair, name, target, check, optimize, i & 1)
		warm = (3 if geometry == 1 else 4) if optimize else 0
		move = slot(head+warm)
		require(pair.original.read(TAIL) == (head+warm+bool(any(target))) % 8)
		if not any(target):
			require(pair.original.read(COUNT) == 0 and pair.original.read(HEAD) == pair.original.read(TAIL))
			continue
		require(pair.original.read(COUNT) == warm+1)
		require(pair.original.read(COOLDOWN) == optimize*70)
		require(pair.original.read(move+4) & 16 == check*16)
		primary = max((3, 2, 0, 1), key=lambda k: abs(target[k]))
		require(pair.original.read(move+12) == primary)
		require(pair.original.read(move+0x194) == abs(target[primary]))


def varied(pair):
	rng = Random(0x1ca24)
	for i in range(768):
		name = (CORRECTED, SURVEY)[i % 2]
		geometry = rng.choice((0, 1, 2, 3, 8, 10))
		count = i % 8
		feed = rng.choice((0, 0.0001, 3, 5, 25, 100, 500, 30000))
		start = tuple(rng.randint(-2500, 2500) for _ in range(4))
		target = tuple(rng.randint(-2500, 2500) for _ in range(4))
		setup(pair, geometry, rng.randrange(8), count, name == CORRECTED, feed,
			rng.choice((0.0, 0.7, 1.0, 1.25, 3.21)), rng.uniform(-1, 1), rng.randrange(2),
			start, (79.5, 80.5, 400, 98.3), i & 255)
		if i % 3 == 0:
			pair.write(DERIVED+0x7e, 1, 1)
		if i % 5 == 0:
			pair.write(MOTION+0xac, pack("<4f", 0.5, 0.3, 0.1, 0.2))
		elif i % 7 == 0:
			pair.write(MOTION+0xac, pack("<4f", *[30000]*4))
		if i % 11 == 0:
			pair.write(COOLDOWN, 1)
		if i % 13 == 0:
			pair.write(MOTION+0x6c, bytes(32))
		if i % 17 == 0:
			pair.write(TOOL+0x20, bits(0.01))
		execute(pair, name, target, rng.randrange(2), rng.randrange(2), i & 1)


def simulate_consumer(pair, delay=1):
	def receive(m, *_):
		m.events.append(("receive", m.read(HEAD), m.read(COUNT), m.cpu.reg_read(MASK)))

	def service(m, *_):
		head = m.read(HEAD)
		count = m.read(COUNT)
		m.events.append(("service", head, count, m.cpu.reg_read(MASK)))
		if len(m.events) >= 2*delay:
			m.events.append(("consume", bytes(m.cpu.mem_read(slot(head), 0x198))))
			m.write(HEAD, (head+1) % 8)
			m.write(COUNT, count-1)

	pair.mock("receive_commands", receive)
	pair.mock("periodic_service", service)


def blended(pair):
	with pair.intercept(*CALLBACKS):
		for i, (name, geometry, optimize, delay) in enumerate(product(
				(CORRECTED, SURVEY), (0, 1, 3), (0, 1), (1, 2, 4))):
			setup(pair, geometry, 7, 8)
			simulate_consumer(pair, delay)
			execute(pair, name, (80, -110, 30, -10), i & 1, optimize, masked=1)
			require(len(pair.original.events) == 2*delay+1)
			require(pair.original.read(COUNT) == 8 and pair.original.read(HEAD) == 0)
		for i, (geom, optimize, x, z, inhibit) in enumerate(product((0, 1), (0, 1),
				(799, 800, 801, 879, 880, 1600, 8000, -12450), (25, 80, 799, 800), (0, 1, 2))):
			setup(pair, geom, i % 8, i % 6, True)
			if inhibit:
				pair.write(FLAGS+(0 if inhibit == 1 else 2), 0x41, 1)
			simulate_consumer(pair)
			execute(pair, SURVEY, (x, 0, z, -73), 1, optimize)
			parts = max(1, (int(abs(x)/80)+9)//10) if not inhibit and z < 800 else 1
			warm = (3 if geom == 1 else 4) if optimize and i % 6 == 0 else 0
			require(pair.original.read(COUNT) == min(i % 6+warm+parts, 8), x, z, inhibit)
		for flags in (0, 32, 64):
			setup(pair, 0, mesh=True)
			pair.write(FLAGS, flags | 1, 1)
			pair.write(DERIVED+12, bytes([1])*6)
			pair.write(MOTION+0x17c, pack("<6i", 100, 200, 300, -100, -200, -300))
			execute(pair, SURVEY, (-350, 777, 800, 0))
			require(pair.original.read(DEST, 8) == int.from_bytes(pack("<2i", -100, 200), "little"))
			require(pair.original.read(FLAGS, 1) == flags)


def edge_inputs(pair):
	for name, address, word in product((SURVEY, CORRECTED),
			(FEED, SCALE, FRACTION, 0x200020d0, 0x200020d4, TOOL+0x20, MOTION+0x3c, MOTION+0xac, MOTION+0x174),
			(0, 1, 0x80000000, 0x3f800000, 0xbf800000, 0x7f7fffff, 0x7f800000, 0xff800000, 0x7fc12345, 0xff812345)):
		setup(pair, 0, 7, 3)
		pair.write(address, word)
		execute(pair, name, (80, -110, -30, -10), 1, 1)
	for name, target in product((CORRECTED, SURVEY), ((-2147483648, 1, 0, 0), (0, 0, 0, -2147483648),
			(0, -2147483648, 0, 0), (0, 0, -2147483648, 2147483647), (123456789, 0, -1, 2147483647))):
		setup(pair)
		execute(pair, name, target, 1, 0)


def timer_motion(pair):
	import thermal_delta_test as motor
	from thermal_step_pins_test import STEP
	from thermal_stepper_test import TIM2, timer_state

	for name, optimize, target in product((SURVEY, CORRECTED), (0, 1),
			((9, -5, 1, 0), (-6, 9, -3, 5), (0, 0, 10, -5), (0, 0, 0, 6), (7, 7, -7, 7))):
		motor.setup(pair, geometry=0, head=7, count=0)
		setup(pair, 0, 7)
		timer_state(pair)
		pair.call("init_tim2")
		execute(pair, name, target, 0, optimize)
		pulses = [0, 0, 0]
		for tick in range(32):
			pair.write(TIM2+0x10, 1, 2)
			pair.call("tim2_irq", masked=tick & 1)
			for axis, pin in enumerate(STEP):
				pulses[axis] += pair.original.events.count(("write", pin, 4, 1))
			if not pair.original.read(COUNT):
				break
		require(not pair.original.read(COUNT) and not pair.original.read(motor.ACTIVE, 1))
		require(pulses == [abs(n) for n in target[:3]], target, pulses)


def edge_ramps(pair):
	values = (0, 1, 0x3f800000, 0x7f7fffff, 0x7f800000, 0xff800000, 0x7fc01234, 0xffc01234, 0xffffffff)
	for scale, edge, peak in product(values, values, (0, 1500, 0xffffffff)):
		move = record(pair, 0, peak=peak)
		pair.write(move+0x4c, scale)
		pair.write(move+0x58, edge)
		pair.write(move+0x5c, edge)
		pair.call("plan_ramps", move)


def verify(pair):
	pair.reset()
	stack_input(pair)
	direct(pair)
	varied(pair)
	blended(pair)
	edge_inputs(pair)
	edge_ramps(pair)
	timer_motion(pair)
