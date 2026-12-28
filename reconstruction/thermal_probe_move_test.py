"""Check relative steps, extrusion guards and final position synchronization."""
from itertools import product
from random import Random
from struct import pack

from machine import SP, require
import reports
import thermal_cartesian_test as line
import thermal_delta_producer_test as delta
from thermal_cartesian_test import FLAGS, CONFIG, COUNT, GROUP, DEST, PLANNED, DERIVED, TAIL
from thermal_delta_test import slot
from thermal_remainder_test import bits

NAME = "probe_move"
SERVICES = (*delta.SERVICES, "wait_motion")
TOOL, TICK, LAST = 0x20001324, 0x2000ce74, 0x20000cc4
CURRENT = 0x20001ff0


def setup(pair, geometry=3, feed=30, **kwargs):
	delta.setup(pair, geometry=geometry, feed=feed, **kwargs)
	pair.write(CONFIG+0x74, 1, 1)
	pair.write(CONFIG+0x60, bits(150))
	pair.write(TOOL+0x38, bits(205))
	pair.write(TICK, 0xfffffff0)
	pair.write(LAST, 0)
	pair.write(DERIVED+0x7e, int(geometry == 3), 1)
	pair.write(SP-136, 0)

	def wait(m, *_):
		m.events.append(("wait", m.read(COUNT), m.read(line.FEED), m.read(CURRENT, 12)))
		m.write(TICK, 46)
	pair.mock("wait_motion", wait)


def execute(pair, target, feed=50, wait=0, check=0, optimize=0, masked=0):
	saved = pair.original.read(line.FEED)
	pair.call(NAME, *target, bits(feed), wait, check, optimize, masked=masked, limit=12000000)
	m = pair.original
	require(m.read(line.FEED) == saved)
	require(m.read(LAST) == m.read(TICK))
	waits = [e for e in m.events if e[0] == "wait"]
	require(len(waits) == bool(wait))
	if wait:
		require(waits[0][2:] == (saved, m.read(CURRENT, 12)))


def normal(pair):
	targets = ((0, 0, 0, 0), (0, 0, 0, 55), (0, 0, 0, -55), (0, 0, -40, 0),
		(-180, 90, 60, 25), (300, 30, -10, -70), (30, -40, 8, 900), (800, -1600, 0, 0))
	for i, (g, single, wait, check, optimize, target) in enumerate(product(
			(0, 1, 3), (0, 1), (0, 1), (0, 1), (0, 1), targets)):
		setup(pair, g, single=single, head=i % 8)
		execute(pair, target, 45, wait, check, optimize, i & 1)
		require(pair.original.read(DEST, 16) == pair.original.read(PLANNED, 16))
		require(pair.original.read(LAST) == (46 if wait else 0xfffffff0))


def guards(pair):
	# Signed tool count, exact 30 degree boundary, debug and forced extrusion.
	for i, (n, threshold, temperature, debug, force) in enumerate(product(
			(0, 1, 2, 255), (29, 30, 30.000002, 150, float("nan")),
			(20, 30, 149.99, 150, 200, float("nan")), (0, 8), (0, 128))):
		setup(pair, 3 if i & 1 else 0, start=(15, 20, -35, 122))
		pair.write(CONFIG+0x74, n, 1)
		pair.write(CONFIG+0x60, bits(threshold))
		pair.write(TOOL+0x38, bits(temperature))
		pair.write(FLAGS+1, force, 1)
		pair.write(FLAGS+3, debug, 1)
		execute(pair, (0, 0, 0, -70))
		suppress = 0 < n < 128 and (debug or (threshold > 30 and temperature < threshold and not force))
		require(pair.original.read(PLANNED+12) == (122 if suppress else 52))


def errors(pair):
	for tower, axis, distance, wait in product(range(3), (0, 1), (20000, 65535, -65535), (0, 1)):
		setup(pair, rate=1, buffered=wait)
		pair.write(delta.CENTERS+8*tower+4*axis, pack("<i", distance))
		execute(pair, (0, 0, 1, 0), wait=wait)
		output = reports.output(pair.original)
		require(b"Invalid delta coordinate" in output and b"moveRelativeDistanceInSteps" in output)
	for tower, single, mask in product(range(3), (0, 1), (0, 64)):
		setup(pair, rate=1, single=single, bottom=6000)
		pair.write(delta.RODS+4*tower, bits(81_000_000) if single else 81_000_000)
		pair.write(FLAGS, (single << 7) | mask, 1)
		execute(pair, (0, 0, -1, 0))
		require(bool(reports.output(pair.original)) == (not mask))
	for mode, optimize in product((0, 3, 4), (0, 1)):
		setup(pair, mode, rate=100)
		pair.write(DERIVED+0x7e, 1, 1)
		pair.write(delta.CENTERS, bytes(24))
		pair.write(delta.TOWER, pack("<3i", *[17000]*3))
		pair.write(delta.RODS, pack("<3I", *[17000**2 + 10000]*3))
		execute(pair, (40, 0, 0, 0), feed=1, optimize=optimize)
		require(b"No move in " in reports.output(pair.original))
		setup(pair, mode, rate=1, single=True)
		pair.write(DERIVED+0x7e, 1, 1)
		pair.write(delta.RODS, 0)
		execute(pair, (0, 0, 20, 0))
		require(b"moveRelativeDistanceInSteps" in reports.output(pair.original))


def extra(pair):
	for g, optimize, target in product((0, 1, 3), (0, 1), (
			(0, 0, 0, 10), (0, 0, 0, -100), (0, 0, 43678, 0), (1, 0, 0, 1600),
			(-900, -20, -1000, -4), (-25, 0, 400, 0), (0, 80, 20, 0))):
		setup(pair, g, rate=45, count=0 if optimize else 8)
		pair.write(DERIVED+0x7e, 1, 1)
		execute(pair, target, 10, 1, 1, optimize)
	for saved in (0, -1, 5, 15, 25):
		setup(pair, rate=10, override=1)
		pair.write(SP-136, bits(saved))
		execute(pair, (80, 0, 0, 0))
		require(pair.original.read(slot(0)+0x64) == bits(max(1, saved)))
	# The relative command bypasses the normal delta top clamp.
	setup(pair, rate=1, soft_top=14000)
	execute(pair, (0, 0, 400, 0))
	require(pair.original.read(delta.TOWER) > 14000)


def varied(pair):
	rng = Random(0x1ac90)
	for i in range(256):
		geometry = rng.choice((0, 1, 3, 3, 4))
		origin = tuple(rng.randint(-400, 400) for _ in range(4))
		steps = tuple(rng.randint(-1200, 1200) for _ in range(4))
		setup(pair, geometry, head=i % 8, count=i % 9, single=i % 2, start=origin, mesh=i % 3 == 0,
			rate=rng.choice((-1, 0, 14, 30, 45, 70)), scale=rng.choice((0.3, 0.9, 1, 1.5)),
			fraction=rng.uniform(-1, 1), steps=(79.5, 80.5, 80, 95))
		pair.write(DERIVED+0x7e, 1, 1)
		pair.write(line.MOTION+0x1c0, pack("<3f", 0.125, -0.75, 0.5))
		if i % 4 == 0:
			pair.write(FLAGS, (i % 2)*128 | 32, 1)
			pair.write(0x2000cd0c, pack("<9f", 1, 0, 0.01, 0, 1, -0.01, 0.01, 0.01, 1))
		execute(pair, steps, rng.choice((0, 25, 50, 80, 120, 30000)), i % 2, i % 3, i % 5)
	for relative in ((-2400, 0, 0, -180), (0, 0, 0, 1), (-1, 0, 1, 0)):
		setup(pair, 3, rate=60, head=2, count=7)
		execute(pair, relative, feed=30, check=1)


def injected(pair):
	# A pure extrusion cannot naturally enable XYZ. Use the same synthetic
	# record test as delta_queue. Select delta first, then switch timing
	# at the group-byte store to reach the copied Cartesian calculations.
	from unicorn import UC_HOOK_MEM_WRITE
	hooks = []
	try:
		for m in pair.machines:
			def select(cpu, kind, address, width, value, machine):
				machine.write(DERIVED+0x7e, int(machine.read(CONFIG+4, 1) == 3), 1)
			at = slot(7)+0x69
			hooks.append((m, m.cpu.hook_add(UC_HOOK_MEM_WRITE, select, m, at, at)))
			m.cpu.ctl_flush_tb()

		def invoke(p, target):
			p.write(DERIVED+0x7e, 1, 1)
			p.write(CONFIG+0x74, 0, 1)
			execute(p, target, feed=5)
		delta.injected_directions(pair, invoke)
	finally:
		for m, hook in hooks:
			m.cpu.hook_del(hook)
			m.cpu.ctl_flush_tb()

	# A simulated consumer can update the timing selector while the
	# producer waits for space. The move is still processed as delta.
	for steps in ((80, 80, 80, 0), (0, 40, 100, 0), (0, 0, 0, 12)):
		setup(pair, 3, rate=1, count=8)
		pair.write(line.MOTION+0xac, pack("<4f", 0.1, 0.05, 0.02, 10))
		pair.mock("receive_commands", lambda m, *_: m.write(DERIVED+0x7e, 0, 1))
		execute(pair, steps)


def verify(pair):
	pair.reset()
	with pair.intercept(*SERVICES):
		normal(pair)
		injected(pair)
		varied(pair)
		guards(pair)
		errors(pair)
		extra(pair)
