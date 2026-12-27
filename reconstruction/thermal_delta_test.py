"""Check the step queue, timer intervals, ramp updates and actual motor GPIO writes."""
from contextlib import contextmanager
from itertools import product
from random import Random
from struct import pack

from machine import require
import reports
import thermal_endstop_test as ends
from thermal_step_pins_test import CONFIG, FLAGS, PENDING, inputs

ACTIVE, MOVE, COUNT, HEAD = 0x20000cc0, 0x20000cd8, 0x20000ce0, 0x20000ce4
BLOCKED, TOTAL, SEGMENT, SIZE, LEFT = (0x20000cf4 + i*4 for i in range(5))
REPEAT, INTERVAL = 0x20002038, 0x20002048
ELAPSED, PROGRESS, RATE = 0x2000ce68, 0x2000ce6c, 0x2000ce70
WIDTH, DEBUG, FAN = CONFIG+0xf4, FLAGS+3, FLAGS+5
DELTA = "step_delta_queue"
MAX = 0xffffffff
RATES = (0, 1, 79999, 80000, 80001, 160000, 160001, 400000, MAX)


def slot(index):
	return 0x20000000 + (index % 8)*0x198


def setup(pair, geometry=3, head=0, count=1, direction=0xff, flags=0, remaining=8, peak=10000, segments=2):
	pair.reset()
	ends.contacts(pair, geometry, 0)
	pair.write(HEAD, head)
	pair.write(COUNT, count)
	pair.write(FLAGS+4, 0x1f, 1)
	pair.write(FLAGS+6, 201, 1)
	pair.write(ends.DERIVED+0x31, 4, 1)
	pair.write(CONFIG+0x74, 1, 1)
	pair.write(CONFIG+0x76, bytes((1, 0, 1, 1)))
	pair.write(CONFIG+0xf9, bytes((1, 0, 1, 0)))
	pair.write(0x20001748, 0x20001324)
	pair.write(REPEAT, 1)
	pair.write(INTERVAL, 8523)
	pair.write(ends.HIT, MAX)
	move = slot(head)
	pair.write(move, pack("<5I", 1, flags, 75, 0, direction))
	pair.write(move+0x18, pack("<8I", remaining, remaining//2, 1, remaining//4, *([remaining//2]*4)))
	pair.write(move+0x4c, pack("<f", 0.001))
	pair.write(move+0x58, pack("<2f", 200, 300))
	pair.write(move+0x68, bytes((segments, 42)))
	pair.write(move+0x6c, max(1, remaining // max(1, segments)))
	for i in range(segments):
		pair.write(move+0x70+12*i, pack("<I4H", 0x70 | (7 if i & 1 else 0), 4, 3, 2, 0))
	pair.write(move+0x178, pack("<IHH6I", 3000, 2, 2, 100000, 8192, peak, peak // 2, peak // 4, remaining))
	return move


def activate(pair, move, per_irq=1):
	pair.write(ACTIVE, 1, 1)
	pair.write(MOVE, move)
	pair.write(TOTAL, pair.original.read(move+0x194))
	pair.write(REPEAT, per_irq)
	pair.write(RATE, pair.original.read(move+0x18c))


def advance(pair, name=DELTA, masked=1):
	return pair.call(name, results=1, masked=masked, limit=500000)


def waiting(pair, name):
	for head, count, warm in product((0, 7), (1, 2, 8), (0, 1, 2, 255)):
		move = setup(pair, head=head, count=count, flags=1)
		pair.write(move+0xc, warm)
		pair.write(move+0x14, 0xfffe8090)
		taken = warm < count
		require(advance(pair, name) == (0xfffe8090 if taken else 2000))
		require(pair.original.read(COUNT) == count-int(taken))
		require(pair.original.read(HEAD) == (head+int(taken)) % 8)
		require(pair.original.read(ACTIVE, 1) == 0)
	for buffered in (False, True):
		move = setup(pair, flags=128)
		reports.configure(pair, buffered)
		require(advance(pair, name) == 2000)
		if name == DELTA:
			require(reports.output(pair.original) == b"BLK 1" + (b"\n" if buffered else b"\r\n"))
			require(pair.original.read(BLOCKED) == move)
		require(advance(pair, name) == 2000 and not reports.output(pair.original))
		require(pair.original.read(COUNT) == 1)
	for count in (1, 8):
		setup(pair, head=7, count=count)
		pair.write(DEBUG, 32, 1)
		require(advance(pair, name) == 1000)
		require(pair.original.read(COUNT) == count-1 and pair.original.read(HEAD) == 0)


def ramp_cases(pair, name):
	for i, (peak, phase, count) in enumerate(product(RATES, range(7), (0, 1, 2, 4))):
		remaining = (8, 1, 1, 2, 5, 5, 0)[phase]
		move = setup(pair, geometry=0, remaining=remaining, peak=peak, segments=0)
		activate(pair, move, count)
		pair.write(move+0x17c, 0 if phase == 4 else 2, 2)
		pair.write(move+0x17e, 3, 2)
		pair.write(move+0x18c, peak)
		pair.write(move+0x190, peak if phase == 1 else 0)
		pair.write(move+0x184, (1 << 18) if i & 1 else MAX)
		pair.write(ELAPSED, (0, 1, 3, 1000, MAX)[i % 5])
		pair.write(PROGRESS, 0 if phase == 0 else 10)
		pair.write(RATE, peak)
		pair.write(move+4, 4 if phase in (2, 3) else 0)
		pair.write(move+0x178, 0xc0000003)
		pair.write(WIDTH, (0, 1, MAX)[i % 3])
		require(advance(pair, name, i & 1) == pair.original.read(INTERVAL))
		if phase == 0:
			rate = pair.original.read(RATE)
			group = 4 if rate > 160000 else 2 if rate > 80000 else 1
			require(pair.original.read(REPEAT) == group)
			require(pair.original.read(INTERVAL) == (21000000 // (rate // group) if rate else 0))


def abort_cases(pair):
	for mode, count, blocked, override in product((0, 1, 3, 8), (1, 2, 4, 8), (0, 1, 2), (0, 1)):
		move = setup(pair, geometry=mode, count=count, head=7, flags=16)
		activate(pair, move)
		pair.write(FAN, override, 1)
		pair.write(SEGMENT, move+0x70)
		pair.write(move+0x70, 0x77)
		ends.contacts(pair, mode, 42)
		for index in range(count-1):
			pair.write(slot(index)+0x69, 42 if blocked != 2 or index != 1 else 43, 1)
			pair.write(slot(index)+4, 128 if index == 1 and blocked == 1 else 0)
		require(advance(pair) == 8523)
		left = max(0, count-2) if blocked else 0
		require(pair.original.read(COUNT) == left and pair.original.read(MOVE) == 0)
		require(pair.original.read(ACTIVE, 1) == 0 and pair.original.read(SEGMENT) == 0)
		require(pair.original.read(0x2000ce0c, 1) == (0 if override else 201))
	for hit in (0, 1, MAX):
		setup(pair)
		ends.contacts(pair, 3, 0, probe=1, probing=1)
		pair.write(ends.HIT, hit)
		require(advance(pair) == (8523 if hit == MAX else 1000))


def trajectories(pair):
	for geometry, count, override, plan in product((0, 1, 2, 3, 8, 9, 10), (1, 2), (0, 1), (0, 1)):
		move = setup(pair, geometry, head=7, count=count)
		pair.write(move, plan)
		pair.write(CONFIG+0x121, bytes([override]*3))
		pair.write(FAN, override, 1)
		pair.write(PENDING, 65535 if plan else 0, 2)
		pair.write(WIDTH, count-1)
		inputs(pair, 5)
		require(advance(pair) == 8523)
		require(pair.original.read(SEGMENT) == move+0x7c)
		for step in range(8):
			advance(pair)
			require(pair.original.read(move+0x194) == 7-step)
			require(pair.original.read(SEGMENT) == (move+0x7c if step < 3 else move+0x70 if step < 7 else 0))
		require(pair.original.read(COUNT) == count-1 and pair.original.read(HEAD) == 0)
		require(pair.original.read(PENDING, 2) == 0)
		require(pair.original.read(0x2000201c) == 0)


def varied(pair):
	rng = Random(0x209b0)
	for i in range(480):
		geometry = rng.choice((0, 1, 2, 3, 8, 9, 10))
		n = rng.choice((0, 1, 2, 22))
		move = setup(pair, geometry, i % 8, i % 8 + 1, rng.randrange(256), 0, n*4 if n else 6,
			rng.choice(RATES), n)
		pair.write(WIDTH, rng.choice((0, 1, 2, MAX)))
		pair.write(CONFIG+0x121, bytes(rng.randrange(2) for _ in range(3)))
		pair.write(FAN, rng.randrange(2), 1)
		pair.write(FLAGS+8, rng.randbytes(2))
		for j in range(max(n-2, 0), n):
			pair.write(move+0x70+12*j, pack("<I4H", rng.randrange(256), *[rng.randrange(6) for _ in range(4)]))
		pair.write(move+0x34, rng.getrandbits(32))
		pair.write(move+0x24, rng.getrandbits(32))
		pair.write(move+0x184, rng.getrandbits(32))
		pair.write(PENDING, i % 2, 2)
		advance(pair, masked=i & 1)
		pair.write(REPEAT, 4)
		advance(pair)
		if pair.original.read(ACTIVE, 1):
			pair.write(REPEAT, 2)
			advance(pair)


@contextmanager
def observe(pair):
	hooks = []
	try:
		for m in pair.machines:
			# A Unicorn write hook on the predicated STRLO at 0x21304
			# changes later IT execution. Compare RATE in final RAM.
			for addr, size in ((slot(0), 0xd08), (0x20002018, 0x38), (ELAPSED, 8)):
				hooks.append((m, m.trace_writes(addr, size)))
			m.cpu.ctl_flush_tb()
		with pair.intercept("buffer_write"):
			yield
	finally:
		for m, hook in hooks:
			m.cpu.hook_del(hook)
			m.cpu.ctl_flush_tb()


def check_delta(pair):
	waiting(pair, DELTA)
	ramp_cases(pair, DELTA)
	abort_cases(pair)
	trajectories(pair)
	varied(pair)


def verify(pair):
	with pair.intercept("buffer_write"):
		check_delta(pair)
	with observe(pair):
		check_delta(pair)
