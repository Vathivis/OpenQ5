# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Full G33 paths with independent virtual carriage contact positions."""
from pathlib import Path
from struct import pack, unpack

from machine import SRAM, require
from native_delta_test import Q5, MACHINE, DELTA, POS, setup, project
from native_model import Algorithms
from native_survey_test import point

SURVEY, LEVEL, RIG = SRAM+0x1000, SRAM+0x1400, SRAM+0x2000
CENTER, TRAVEL, DOWN, UP, RETURN, SETTLE, DONE, ERROR = range(1, 9)
SETTINGS, PATH, INPUTS, EARLY, MISS, BOUNCE, STUCK, STOP, DEADLINE, RECORD = range(1, 11)
PRIOR = pack("<HH169h", 5, 0, *([13]*169))


class Scan:
	def __init__(self, a, n=5, rim=0, start=1880, profile=Q5):
		self.a = a
		self.d = setup(a, profile)
		self.start = start
		a.set(SURVEY, PRIOR+bytes(350))
		a.set(POS, pack("<3i", 0, 0, start))
		a.set(LEVEL, bytes(300))
		self.ok = a.call("level_begin", LEVEL, SURVEY, DELTA, MACHINE, POS, n, rim, limit=5000000)
		if not self.ok:
			return
		self.heights = [(i*23)%81-40 for i in range(n*n)]
		self.heights[0], self.heights[1] = -160, 160
		rig = pack("<3i4I", *project(self.d, (0, 0, start)), 0, 0, 0, 0)
		for k in range(n*n):
			x, y, index = point(n, rim, k)
			target = project(self.d, (x, y, 1480+self.heights[index]))
			rig += pack("<3i", *target)
		a.set(RIG, rig)

	def state(self):
		return unpack("<6I3i", self.a.memory(LEVEL, 36))

	def old(self):
		require(self.a.memory(SURVEY, 342) == PRIOR)
		require(self.a.memory(SURVEY+684, 4) == bytes(4))

	def until(self, phase):
		require(self.ok)
		for _ in range(1200):
			code = self.a.call("fixture_scan", LEVEL, RIG, phase, 600, limit=5000000)
			require(code in (0, 1), code, self.state(), self.a.memory(RIG, 28))
			if code:
				require(self.state()[0] == phase, phase, self.state())
				return
			self.old()
		raise AssertionError("excessive scan duration")

	def tick(self, raw, extra=0):
		return self.a.call("level_tick", LEVEL, raw, self.state()[2]+extra, limit=5000000)

	def fault(self, why):
		require(self.state()[:5] == (ERROR, why, 0, 0, 0), self.state(), why)
		self.old()
		require(self.a.memory(SURVEY+688, 4) == bytes(4))
		require(not self.tick(0))

	def complete(self, n, rim):
		self.until(SETTLE)
		self.old()
		require(self.state()[5] == n*n-1)
		self.until(DONE)
		x, y, z, ticks, hits, high, pauses = unpack("<3i4I", self.a.memory(RIG, 28))
		require((x, y, z) == project(self.d, (0, 0, 1880)))
		require(hits == n*n and not high and pauses == 3*hits, hits, pauses)
		require(self.state() == (DONE, 0, 0, 0, 0, n*n, 0, 0, 1880))
		require(self.a.memory(SURVEY+684, 8) == pack("<II", 1, 0))
		require(self.a.memory(SURVEY+342, 4+2*n*n) == pack(f"<HH{n*n}h", n, rim, *self.heights))
		return ticks


def run():
	arm = Algorithms("level", "level", "path", "delta", "survey",
		extra=(Path(__file__).with_name("native_scan_fixture.c"),))
	for n, rim in ((5, 0), (10, 0), (13, 89)):
		s = Scan(arm, n, rim, 17322)
		ticks = s.complete(n, rim)
		print("PASS G33", n, "by", n, "rim", rim, n*n, "contacts,", ticks, "events", flush=True)
	for args in (dict(n=4), dict(n=14), dict(rim=88), dict(start=1879),
			dict(profile=dict(Q5, probe=(0, 100, 18500))), dict(profile=dict(Q5, probe=(0, 0, 0))),
			dict(profile=dict(Q5, printable=90000))):
		Scan(arm, **args).fault(SETTINGS)
	for phase in (CENTER, TRAVEL, DOWN, UP, RETURN, SETTLE):
		s = Scan(arm, start=17322)
		s.until(phase)
		require(not s.tick(16))
		s.fault(STOP)
	for raw, extra, reason in ((1, 0, INPUTS), (8, 0, INPUTS), (0, 201, DEADLINE), (0, -1, DEADLINE)):
		s = Scan(arm)
		require(not s.tick(raw, extra))
		s.fault(reason)
	s = Scan(arm)
	s.until(DOWN)
	require(not s.tick(8))
	s.fault(EARLY)
	s = Scan(arm)
	s.until(DOWN)
	for _ in range(560):
		require(s.tick(0) and s.state()[3:5] == (7, 0))
	require(not s.tick(0) and s.state()[-1] == 1320)
	s.fault(MISS)
	s = Scan(arm)
	s.until(DOWN)
	for _ in range(400):
		require(s.tick(0))
	for i in range(8):
		require(s.tick(8 if i%2 == 0 else 0) and not s.state()[3])
	require(not s.tick(8))
	s.fault(BOUNCE)
	s = Scan(arm)
	s.until(UP)
	for _ in range(160):
		require(s.tick(8))
	require(not s.tick(8))
	s.fault(STUCK)
	s = Scan(arm)
	s.until(SETTLE)
	require(s.tick(0) and s.tick(0) and not s.tick(8))
	s.fault(INPUTS)
	print("PASS 22 failed scans retained the previous map and blocked further steps")


if __name__ == "__main__":
	run()
