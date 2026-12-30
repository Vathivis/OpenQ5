# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Exercise volatile M323 changes on the ARM interpreter and a numerical Q5."""
from struct import pack

from machine import require
from native_delta_test import Q5, geometry, project
from native_executor_test import GAINS, MACHINE, PARAMETER, POSITION, PROBE, Runtime, UNITS
from native_g33_test import MAP
from native_model import Algorithms
from native_survey_test import point


def survey(value, *, active=0, grid=13, rim=89, next_node=0, stale=0):
	cells = [0]*169
	for i in range(169):
		x, y, index = point(13, 89, i)
		cells[index] = value(x, y) if callable(value) else value
	record = pack("<HH169h", grid, rim, *cells)
	other = pack("<H", stale)+bytes(340)
	return (other+record if active else record+other)+pack("<II", active, next_node)


def locked(a):
	for raw in (survey(0, grid=4), survey(0, grid=14), survey(0, rim=95), survey(161),
			survey(-161), survey(0, active=2), survey(0, next_node=168), survey(0, stale=5)):
		a.set(MAP, raw)
		r = Runtime(a)
		require(not r.call("map", MAP, 1))
		require(not r.call("init", MACHINE, GAINS, MAP, 400, r.now))
		r.stopped(PROBE)
	a.set(MAP, survey(12))
	r = Runtime(a)
	require(not r.call("map", 0, 0) and not r.call("map", MAP, 2))
	require(r.submit("G2", end=False) and not r.call("map", MAP, 1))
	r.line("8")
	require(not r.call("map", MAP, 1))
	r = Runtime(a)
	r.line("M323")
	r.line("M323 S0")
	require(not r.submit("M323 S1"))
	r.stopped(PROBE)
	for line in ("M323 S1 P1", "M323 P1", "M323 S1 P-1", "M323 S.1", "M323 S0 X1"):
		r = Runtime(a)
		require(r.call("map", MAP, 0))
		require(not r.submit(line))
		r.stopped(PARAMETER)
	# A negative correction near the maximum height needs an unreachable
	# logical Z. A positive offset at Z0 has the opposite problem.
	for sign, low in ((-12, False), (12, True)):
		a.set(MAP, survey(sign))
		r = Runtime(a)
		require(r.call("map", MAP, 0))
		r.line("G28")
		r.line("G1 Z0 F4800" if low else "G1 Z218.5")
		before = r.position(), r.axes.copy()
		require(not r.submit("M323 S1"))
		r.stopped(POSITION)
		require(r.position()[:10] == before[0][:10] and before[1] == r.axes)
	print("PASS invalid, incomplete and missing grids, late binding, writes and both Z limits", flush=True)


def stationary(a):
	raw = survey(12, active=1)
	a.set(MAP, raw)
	r = Runtime(a)
	require(r.call("map", MAP, 0) and not r.call("map", MAP, 1))
	r.line("M323 S1 P0")
	require(not r.position()[10])
	r.line("G28")
	require(r.position()[2] == (17322-12)*125 and r.axes == [140]*3+[0])
	r.line("G1 X-6.6667 Y-2.084 Z40.004 F3000")
	r.line("G92 Z15 E4")
	p = r.position()
	axes, steps, events = r.axes.copy(), r.steps.copy(), r.n
	for _ in range(5):
		for line, extra in (("M323 S0", 1500), ("M323", 1500), ("M323 S-1", 1500),
				("M323 S2", 0), ("M323 S1", 0)):
			r.line(line)
			require(r.axes == axes and r.steps == steps and r.n == events)
			require(r.position() == p[:2]+(p[2]+extra,)+p[3:], r.position())
			require(r.state()[3:6] == (0, 0, 0))
	r.line("G91")
	r.line("M323 S0")
	r.line("G1 Z1")
	r.line("M323 S1")
	r.line("G90")
	r.line("G1 Z16")
	require(r.axes == [v+80 for v in axes[:3]]+[0] and r.position()[2] == p[2]+10000)
	require(a.memory(MAP, len(raw)) == raw)
	print("PASS 25 stationary changes, fractional Z, G92, relative and absolute travel", flush=True)


def curve(a):
	raw = survey(lambda x, y: 4+(x-y)//800)
	a.set(MAP, raw)
	r = Runtime(a, limit=17500)
	require(r.call("map", MAP, 1))
	d = geometry(Q5)
	start = project(d, (0, 0, 17322))
	def actual(x, y, z):
		return [140+h-s for h, s in zip(project(d, (x, y, z)), start)]+[0]
	r.line("G28")
	r.line("G1 Z20 F3600")
	require(r.axes == actual(0, 0, 1604), r.axes)
	r.line("G1 X89")
	require(r.axes == actual(7120, 0, 1612), r.axes)
	r.line("G3 X0 Y89 I-89 J0")
	require(r.axes == actual(0, 7120, 1595), r.axes)
	r.line("M323 S0")
	require(r.axes == actual(0, 7120, 1595) and r.position()[2] == 1595*125)
	r.line("G1 Z20")
	r.line("G2 X89 Y0 I0 J-89")
	require(r.axes == actual(7120, 0, 1600))
	r.line("M323 S1")
	require(r.axes == actual(7120, 0, 1600) and r.position()[2] == 1588*125)
	r.line("G1 X95 Z20")
	require(r.axes == actual(7600, 0, 1613))
	r.line("G1 X0")
	r.line("G28")
	require(r.axes == [140]*3+[0] and r.position()[2] == (17322-4)*125)
	require(a.memory(MAP, len(raw)) == raw)
	print("PASS corrected lines, opposite arcs, both outer rings and re-home,", r.n, "events")


def run():
	arm = Algorithms("native-correction", *UNITS)
	locked(arm)
	stationary(arm)
	curve(arm)


if __name__ == "__main__":
	run()
