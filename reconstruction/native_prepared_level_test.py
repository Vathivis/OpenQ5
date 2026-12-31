# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Exercise the prepared survey clock and probe model on isolated ARM code."""
from pathlib import Path
from struct import pack, unpack

from machine import SRAM, require
from native_delta_test import DELTA, MACHINE, POS, Q5, project, setup
import native_level_test as virtual
from native_model import Algorithms
from native_survey_test import point

from native_level_test import DOWN, DONE, ERROR, LEVEL, RIG, SETTLE, SURVEY, UP
from native_level_test import BOUNCE, DEADLINE, EARLY, INPUTS, MISS, SETTINGS, STOP, STUCK

ROUTE = SRAM+0x4000
CLEARANCE, PROBE_HEIGHT = 1880, 1480
LOW, HIGH = 1440, 1640
SOURCE = Path(__file__).parent


class Prepared:
	def __init__(self, a, n=5, rim=0, *, reset_survey=True, profile=Q5):
		self.a, self.n, self.rim = a, n, rim
		self.d = setup(a, profile)
		self.geometry = a.memory(DELTA, 68)
		if reset_survey:
			a.set(SURVEY, virtual.PRIOR+bytes(350))
		self.active, pending = unpack("<II", a.memory(SURVEY+684, 8))
		require(self.active in (0, 1) and not pending)
		self.prior = a.memory(SURVEY+342*self.active, 342)
		self.route_size = a.call("prepared_route_size")
		require(ROUTE+self.route_size <= SRAM+0xe000)
		a.set(ROUTE, bytes(self.route_size))
		require(a.call("grid_prepare", ROUTE, DELTA, n, rim, limit=24000000), n, rim)
		self.route = a.memory(ROUTE, self.route_size)
		grid, radius, self.xy_groups = unpack("<3I", self.route[-12:])
		require((grid, radius) == (n, rim) and self.xy_groups > 0)
		self.heights = [(i*23)%121-38 for i in range(n*n)]
		self.heights[:2] = [LOW-PROBE_HEIGHT, HIGH-PROBE_HEIGHT]
		self.center = project(self.d, (0, 0, CLEARANCE))
		rig = pack("<3i8I", *self.center, *([0]*8))
		for i in range(n*n):
			x, y, index = point(n, rim, i)
			z = PROBE_HEIGHT+self.heights[index]
			rig += pack("<4i", *project(self.d, (x, y, z)), z)
		a.set(RIG, rig)

	def begin(self, known=(0, 0, CLEARANCE), route=ROUTE, geometry=DELTA):
		self.a.set(POS, pack("<3i", *known))
		self.a.set(LEVEL, bytes(300))
		return self.a.call("level_begin_prepared", LEVEL, SURVEY, geometry, MACHINE, POS, route, limit=5000000)

	def state(self):
		return unpack("<6I3i", self.a.memory(LEVEL, 36))

	def rig(self):
		return unpack("<3i8I", self.a.memory(RIG, 44))

	def old(self, *, stopped=False):
		active, pending = unpack("<II", self.a.memory(SURVEY+684, 8))
		require(active == self.active and (not stopped or not pending), active, pending)
		require(self.a.memory(SURVEY+342*active, 342) == self.prior)

	def frozen(self):
		require(self.a.memory(ROUTE, self.route_size) == self.route)
		require(self.a.memory(DELTA, 68) == self.geometry)

	def drive(self, phase, result=1):
		for _ in range(1200):
			code = self.a.call("prepared_rig", LEVEL, RIG, phase, 600, limit=5000000)
			if code:
				require(code == result, code, result, self.state(), self.rig())
				if code == 1:
					require(self.state()[0] == phase, phase, self.state())
				self.frozen()
				return
			self.old()
		raise AssertionError("Excessive prepared scan duration")

	def tick(self, raw=0, elapsed=5000):
		return self.a.call("level_tick", LEVEL, raw, elapsed, limit=5000000)

	def poll(self, raw):
		return self.a.call("level_poll", LEVEL, raw)

	def recheck(self, phase, raw):
		return self.a.call("level_recheck", LEVEL, phase, raw)

	def failed(self, reason):
		require(self.state()[:5] == (ERROR, reason, 0, 0, 0), reason, self.state())
		self.old(stopped=True)
		self.frozen()
		require(not self.tick() and not self.poll(0) and not self.recheck(DOWN, 0))

	def descend_to(self, z):
		require(self.state()[0] == DOWN)
		for _ in range(self.state()[-1]-z):
			require(self.tick() and self.state()[3:5] == (7, 0) and self.recheck(DOWN, 0), self.state())
		require(self.state()[-1] == z)

	def complete(self):
		self.drive(SETTLE)
		self.old()
		require(self.state()[5] == self.n*self.n-1)
		require(self.tick(elapsed=5000) and self.tick(elapsed=6000))
		self.old()
		self.drive(DONE)
		x, y, z, ticks, hits, closed, stationary, down, up, lateral, _ = self.rig()
		wanted = sum(CLEARANCE-PROBE_HEIGHT-height for height in self.heights)
		require((x, y, z) == self.center and lateral == self.xy_groups, self.rig(), self.center, self.xy_groups)
		require((hits, closed, stationary, down, up) == (self.n*self.n, 0, 3*hits, wanted, wanted), self.rig())
		require(ticks == lateral+down+up+stationary+hits+1, self.rig())
		require(self.state() == (DONE, 0, 0, 0, 0, self.n*self.n, 0, 0, CLEARANCE))
		active, pending = unpack("<II", self.a.memory(SURVEY+684, 8))
		require(active == self.active^1 and not pending)
		expected = pack(f"<HH{self.n*self.n}h", self.n, self.rim, *self.heights)
		require(self.a.memory(SURVEY+342*active, len(expected)) == expected)
		# Publishing the new bank clears the grid field in the old bank.
		require(self.a.memory(SURVEY+342*self.active, 342) == b"\0\0"+self.prior[2:])
		print("PASS prepared", self.n, "by", self.n, "rim", self.rim, hits, "contacts",
			lateral, "XY and", wanted, "groups each way on Z", flush=True)


def admission(a):
	for known, route, geometry in (((1, 0, CLEARANCE), ROUTE, DELTA), ((0, 0, CLEARANCE-1), ROUTE, DELTA),
			((0, 0, CLEARANCE+1), ROUTE, DELTA), ((0, 0, CLEARANCE), 0, DELTA),
			((0, 0, CLEARANCE), ROUTE, DELTA+0x100)):
		s = Prepared(a)
		require(not s.begin(known, route, geometry))
		s.failed(SETTINGS)
	for changes in (dict(probe=(0, 1, 18500)), dict(probe=(0, 0, 18499))):
		s = Prepared(a, profile=dict(Q5, **changes))
		require(not s.begin())
		s.failed(SETTINGS)
	s = Prepared(a)
	# Q5Machine.probe_high follows drive, hotend, and bed after 29 int32_t fields.
	a.set(MACHINE+119, b"\x01")
	require(not s.begin())
	s.failed(SETTINGS)
	print("PASS prepared scans refused without a route, the exact probe, or the known clearance", flush=True)


def started(a):
	s = Prepared(a)
	require(s.begin())
	return s


def clock_and_inputs(a):
	for phase in (virtual.TRAVEL, DOWN, UP, virtual.RETURN, SETTLE):
		for elapsed in (4999, 6001):
			s = started(a)
			s.drive(phase)
			require(not s.tick(elapsed=elapsed))
			s.failed(DEADLINE)
	for raw, reason in ((1, INPUTS), (2, INPUTS), (4, INPUTS), (8, INPUTS), (16, STOP)):
		s = started(a)
		require(not s.poll(raw))
		s.failed(reason)
	s = started(a)
	s.drive(DOWN)
	first_leg = s.rig()[9]
	s = started(a)
	a.set(RIG+40, pack("<I", 1))
	s.drive(DOWN, result=5)
	require(s.rig()[9] == first_leg-1 and s.rig()[7] == 0)
	s.failed(INPUTS)
	print("PASS clock limits, raw inputs, and PA11 on the last lateral group", flush=True)


def contact_faults(a):
	s = started(a)
	s.drive(DOWN)
	s.descend_to(HIGH+1)
	require(s.tick() and s.state()[-1] == HIGH)
	require(not s.recheck(DOWN, 8) and s.state()[-1] == HIGH+1)
	s.failed(EARLY)
	s = started(a)
	s.drive(DOWN)
	s.descend_to(LOW)
	require(not s.tick() and s.state()[-1] == LOW)
	s.failed(MISS)
	for before_pulse in (False, True):
		s = started(a)
		s.drive(DOWN)
		s.descend_to(PROBE_HEIGHT)
		if before_pulse:
			require(s.tick() and s.state()[-1] == PROBE_HEIGHT-1)
			require(s.recheck(DOWN, 8) and not s.state()[3] and s.state()[-1] == PROBE_HEIGHT)
		else:
			require(s.poll(8))
		# A reopened input cannot resume the descent. Only three
		# consecutive scheduled closures can begin the return.
		for i, raw in enumerate((0, 8, 8, 8)):
			require(s.poll(raw) and s.tick(raw) and not s.state()[3] and s.state()[-1] == PROBE_HEIGHT)
			require(s.state()[0] == (UP if i == 3 else DOWN), s.state())
	s = started(a)
	s.drive(DOWN)
	s.descend_to(PROBE_HEIGHT)
	for i in range(8):
		raw = 8 if not i%2 else 0
		require(s.poll(raw) and s.tick(raw) and not s.state()[3] and s.state()[-1] == PROBE_HEIGHT)
	require(not s.tick(8))
	s.failed(BOUNCE)
	for keep_closed in (True, False):
		s = started(a)
		s.drive(UP)
		z = s.state()[-1]
		resulting_groups, raw = (160, 8) if keep_closed else (3, 0)
		for _ in range(resulting_groups):
			require(s.poll(raw) and s.tick(raw) and s.state()[3:5] == (7, 7) and s.recheck(UP, raw), s.state())
		require(s.state()[-1] == z+resulting_groups and not s.poll(8))
		s.failed(STUCK)
	print("PASS late probe rollback, exact contact limits, eight unstable observations, and release faults", flush=True)


def nominal(a):
	for n, rim in ((5, 0), (10, 0), (13, 89)):
		s = Prepared(a, n, rim)
		require(s.begin())
		s.complete()
	s = Prepared(a, reset_survey=False)
	require(s.begin())
	s.drive(SETTLE)
	require(s.active == 1 and s.tick() and s.tick())
	require(not s.poll(8))
	s.failed(INPUTS)
	print("PASS a late abort kept the previous complete survey active", flush=True)


def virtual_regression(a):
	legacy = Algorithms("prepared-level-legacy", "level", "path", "survey", "delta", revision=15,
		extra=(SOURCE/"native_scan_fixture.c",))
	legacy_ticks = virtual.Scan(legacy, 5, 0, 17322).complete(5, 0)
	s = virtual.Scan(a, 5, 0, 17322)
	require(s.complete(5, 0) == legacy_ticks)
	print("PASS original virtual scan retained its map, return coordinate, and", legacy_ticks, "events", flush=True)


def run():
	a = Algorithms("prepared-level-board", "level", "grid_route", "path", "survey", "delta", revision=16,
		extra=(SOURCE/"native_prepared_fixture.c", SOURCE/"native_scan_fixture.c"))
	admission(a)
	clock_and_inputs(a)
	contact_faults(a)
	nominal(a)
	virtual_regression(a)


if __name__ == "__main__":
	run()
