"""Check delta subdivision, tower limits and the queue state after rejection."""
from itertools import product
from random import Random
from struct import pack, unpack

from machine import SP, require
import reports
import thermal_cartesian_test as line
from thermal_cartesian_test import FLAGS, CONFIG, COUNT, HEAD, GROUP, DEST, PLANNED, DERIVED, TAIL
from thermal_delta_test import slot
from thermal_remainder_test import bits

NAME = "delta_queue"
CACHE, TOWER, TOP, RODS, BOTTOM, CENTERS = 0x20000ce8, 0x20001fe0, 0x2000204c, 0x20002050, 0x20002064, 0x20002068
RATES = 0x20002030
LAYOUT = (-6800, -4000, 6800, -4000, 0, 8000)
SERVICES = ("buffer_write", *line.CALLBACKS)


def setup(pair, geometry=3, single=False, rate=60, soft_top=24000, bottom=0, buffered=True, **kwargs):
	line.setup(pair, geometry, **kwargs)
	pair.write(DERIVED+0x7e, 1, 1)
	pair.write(FLAGS, (int(single) << 7) | 1, 1)
	pair.write(RATES, pack("<2h", rate, rate+1))
	pair.write(TOP, pack("<i", soft_top))
	pair.write(RODS, pack("<3f" if single else "<3I", *[17000**2]*3))
	pair.write(BOTTOM, pack("<i", bottom))
	pair.write(CENTERS, pack("<6i", *LAYOUT))
	pair.write(TOWER, pack("<3i", 15058, 15058, 15000))
	pair.write(CACHE, bytes(12))
	pair.write(SP-148, 0)
	pair.write(SP-104, 815)
	line.simulate_consumer(pair)
	reports.configure(pair, buffered)


def execute(pair, target, check=0, optimize=0, soft=1, masked=0):
	pair.write(DEST, pack("<4i", *target))
	return pair.call(NAME, check, optimize, soft, masked=masked, results=1, limit=12000000)


def normal(pair):
	targets = ((0, 0, 0, 0), (0, 0, 0, 30), (0, 0, 0, -40), (1, 0, 0, 0), (0, 0, -20, 0),
		(-128, 35, -20, 12), (20, 0, 80, -45), (8, -8, 8, 256), (220, 100, -16, -100),
		(-400, -55, 0, 2), (1750, 350, 60, 200), (0, 2400, 0, 0))
	for i, (target, single, check, optimize) in enumerate(product(targets, (0, 1), (0, 1), (0, 1))):
		setup(pair, single=single, head=i % 8)
		require(execute(pair, target, check, optimize, i & 1, i & 1) == 1, target)
		require(pair.original.read(DEST, 16) == pair.original.read(PLANNED, 16))
		require(pair.original.read(GROUP, 1) == 254+bool(any(target)))
		if any(target):
			require(pair.original.read(COUNT) and not pair.original.read(FLAGS, 1) & 1)
		else:
			require(pair.original.read(COUNT) == 0 and pair.original.read(FLAGS, 1) & 1)


def subdivisions(pair):
	# A duration of one second makes the requested rate the segment count.
	for i, (n, optimize, count, geometry) in enumerate(product(
			(1, 2, 21, 22, 23, 43, 44, 45, 67, 89, 190, 218), (0, 1), (0, 8), (1, 3))):
		setup(pair, geometry, rate=n, feed=10, head=i % 8, count=count)
		require(execute(pair, (800, 0, 0, 0), 1, optimize))
		parts = (n+21)//22
		last = slot(pair.original.read(TAIL)-1)
		require(pair.original.read(last+0x68, 1) == n//parts)
		expected = parts+count+((3 if geometry == 1 else 4) if optimize and not count else 0)
		require(pair.original.read(COUNT) == min(8, expected))
		require(sum(e[0] == "consume" for e in pair.original.events) == max(0, expected-8))
		require(pair.original.read(CACHE) == (n//parts)*parts % 15)
	for step in (1, 43677, 43678, 43679, 43680, 87357, -43678):
		setup(pair, rate=1, bottom=-200000, soft_top=200000)
		require(execute(pair, (0, 0, step, 0)))
		require(pair.original.read(slot(0)+0x68, 1) == (abs(step)+43680)//43679)


def limits(pair):
	for mode, soft, single, mask in product((0, 3, 4), (0, 1), (0, 1), (0, 64)):
		setup(pair, mode, single, rate=1, soft_top=14000, bottom=17000)
		pair.write(FLAGS, (single << 7) | mask, 1)
		ok = execute(pair, (0, 0, 600, 0), 1, 0, soft)
		require(ok == bool(mask))
		output = reports.output(pair.original)
		if ok:
			top = pair.original.read(TOWER)
			require(not output and (top == 14000 if soft and mode == 3 else top > 14000))
		else:
			require(b"Invalid" in output and (b"hit floor" in output) != bool(single))
			require(b"queueDeltaMove" in output)
			require(pair.original.read(COUNT) == 0)
	for tower, axis, distance, buffered in product(range(3), (0, 1), (65534, 65535, -65535, 20000), (0, 1)):
		setup(pair, buffered=buffered, rate=1)
		pair.write(CENTERS+8*tower+4*axis, pack("<i", distance))
		require(execute(pair, (0, 0, 1, 0)) == 0)
		output = reports.output(pair.original)
		which = b"ABC"[tower:tower+1]+b"pos "+b"xy"[axis:axis+1]
		require(which+(b" steps" if abs(distance) > 65534 else b" square") in output, output)
	for tower, single in product(range(3), (0, 1)):
		setup(pair, single=single, rate=1)
		pair.write(RODS+4*tower, bits(81_000_000) if single else 81_000_000)
		pair.write(BOTTOM, 6000)
		require(not execute(pair, (0, 0, -1, 0)))
		output = reports.output(pair.original)
		require((b"ABC"[tower:tower+1]+b" hit floor" in output) != bool(single))
	for i, (geometry, single, optimize) in enumerate(product((0, 3, 4), (0, 1), (0, 1))):
		# A later part fails after one or more records have been committed.
		setup(pair, geometry, single, head=7, rate=30, feed=40, start=(0, 0, 0, 50))
		require(not execute(pair, (12000, 0, 0, 432), 1, optimize))
		require(0 < pair.original.read(PLANNED) < 12000)
		require(pair.original.read(GROUP, 1) == 254)
		require(pair.original.read(PLANNED+12) != 432)
		require(b"move ignored" in reports.output(pair.original))


def unusual(pair):
	for mode, optimize, count, override in product((0, 1, 3, 4), (0, 1), (0, 8), (0, 1)):
		setup(pair, mode, head=7, count=count, override=override, steps=(80, 80, 80, 95))
		pair.write(line.MOTION+0x48, bits(-1/95 if override else 1/95))
		pair.write(DERIVED+0x7e, int(mode == 3), 1)
		require(execute(pair, (0, 0, 0, -88), 1, optimize))
		require(pair.original.read(COUNT))
	for mode, n in product((0, 3, 4), (1, 100)):
		setup(pair, mode, rate=n, feed=1)
		pair.write(CENTERS, bytes(24))
		pair.write(TOWER, pack("<3i", *[17000]*3))
		pair.write(RODS, pack("<3I", *[17000**2 + 10000]*3))
		ok = execute(pair, (40, 0, 0, 0))
		require(ok == (n == 1))
		if n != 1:
			require(b"No move in " in reports.output(pair.original))
	for one in (0, 1):
		# 65,535 pulses shares its return code with an invalid coordinate.
		setup(pair, 3, one, rate=1)
		pair.write(TOWER+8, pack("<i", 15001-65535))
		require(execute(pair, (0, 0, 1, 0)) == 0)
		require(b"queueDeltaMove" in reports.output(pair.original))
	for override, saved in product((0, 1), (-1, 0, 1, 5, 15, 25)):
		setup(pair, override=override, rate=10, feed=50)
		pair.write(SP-148, bits(saved))
		require(execute(pair, (80, 0, 0, 0)))
		require(pair.original.read(slot(0)+0x64) == bits(max(1, saved) if override else 1))


def varied(pair):
	rng = Random(0x1eaa0)
	for i in range(384):
		mode = rng.choice((0, 1, 3, 3, 3, 4))
		single = i & 1
		start = tuple(rng.randint(-400, 400) for _ in range(4))
		target = tuple(rng.randint(-1500, 1500) for _ in range(4))
		feed = rng.choice((0, 20, 40, 80, 100, 120, 500, 30000))
		setup(pair, mode, single, rng.choice((-1, 0, 14, 30, 45, 70)), head=i % 8, count=i % 9,
			start=start, scale=rng.choice((0.3, 0.9, 1, 1.5)), fraction=rng.uniform(-1, 1),
			feed=feed, steps=(80.5, 79.5, 80.25, 95), mesh=i % 3 == 0, pattern=i & 255)
		if i % 4 == 0:
			pair.write(DERIVED+0x7e, 0, 1)
			pair.write(SP-104, (i*397) & 0xffff)
		if i % 5 == 0:
			pair.write(line.MOTION+0xac, pack("<4f", 0.01, 0.02, 10, 0.1))
		if i % 7 == 0:
			pair.write(CACHE, pack("<iii", 14, target[2], 100))
		if i % 11 == 0:
			pair.write(line.COOLDOWN, 3)
		if i % 13 == 0:
			pair.write(TOP, 15100)
		execute(pair, target, rng.randrange(2), rng.randrange(2), rng.randrange(2), i & 1)


def injected_directions(pair, invoke=execute):
	# A pure extrusion cannot set XYZ bits. Inject them after writing the
	# group byte to compare the otherwise dormant copies of the axis math.
	from unicorn import UC_HOOK_MEM_WRITE
	hooks = []
	active = slot(7)
	try:
		for m in pair.machines:
			def inject(cpu, kind, address, width, value, machine):
				machine.write(active+0x10, axes)
				machine.write(active+0x18, pack("<3I", 8, 16, 32))
				machine.events.append(("synthetic directions", axes))
			hooks.append((m, m.cpu.hook_add(UC_HOOK_MEM_WRITE, inject, m, active+0x69, active+0x69)))
			m.cpu.ctl_flush_tb()
		for axes, geom, scale in product((0x40, 0x70, 0x77, 0xf0, 0xff), (0, 3), (-1, 1)):
			setup(pair, geom, head=0, count=7, feed=5)
			pair.write(0x200020d4, bits(-1))
			pair.write(line.MOTION+0x48, bits(scale))
			pair.write(DERIVED+0x7e, int(geom == 3), 1)
			invoke(pair, (0, 0, 0, 88))
			require(("synthetic directions", axes) in pair.original.events)
	finally:
		for m, hook in hooks:
			m.cpu.hook_del(hook)
			m.cpu.ctl_flush_tb()


def short_axis(pair):
	# A one-step X change over many parts starts with pure E records.
	for x, e in ((1, 1600), (-2, -1600)):
		setup(pair, 3, rate=45, feed=10)
		require(execute(pair, (x, 0, 0, e)))
		require(pair.original.read(slot(0)+0x10) & 0xf0 == 0x80)


def verify(pair):
	pair.reset()
	with pair.intercept(*SERVICES):
		normal(pair)
		short_axis(pair)
		injected_directions(pair)
		unusual(pair)
		varied(pair)
		subdivisions(pair)
		limits(pair)
