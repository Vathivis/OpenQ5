# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""G28, G33, probe removal and compensated travel on a numerical Q5."""
from copy import copy
from struct import pack, unpack

from machine import SRAM, require
from native_delta_test import Q5, geometry, project
from native_executor_test import Runtime, RUN, UNITS, LEVEL, REMOVE, PROBE, POSITION, CANCEL, TEMPERATURE
from native_travel_test import NOT_HOMED
from native_level_test import PRIOR
from native_model import Algorithms
from native_survey_test import point

MAP = SRAM+0x4400


def failure_cases(a):
	a.set(MAP, PRIOR+bytes(350))
	r = Runtime(a)
	require(not r.call("attach", MAP, 13, 89, r.now))
	r.line("G28")
	for args in ((14, 89), (13, 88), (4, 0)):
		require(not r.call("attach", MAP, *args, r.now))
	require(not r.submit("G33"))
	r.stopped(PROBE)
	r = Runtime(a)
	r.line("G28")
	r.line("M104 S40")
	require(not r.call("attach", MAP, 13, 89, r.now))
	for case in ("cancel", "closed", "temp", "rise", "command"):
		r = Runtime(a)
		r.line("G28")
		require(r.call("attach", MAP, 13, 89, r.now))
		if case == "command":
			require(not r.submit("M104 S40"))
		else:
			require(r.submit("G33") and r.state()[0] == LEVEL)
			if case in ("temp", "rise"):
				value = 290 if case == "temp" else 310
				require(not r.call("sample", r.next_sample//1000, value, 200, 0))
				if case == "rise":
					require(r.heat()[0] == 8)
			else:
				require(not r.tick(16 if case == "cancel" else 8))
		r.stopped({"cancel": CANCEL, "rise": TEMPERATURE}.get(case, PROBE))
		require(a.memory(MAP, 342) == PRIOR and a.memory(MAP+684, 8) == bytes(8))
	print("PASS G33 requires an explicit cold setup, valid settings and live interlocks", flush=True)


def surveyed(a, grid, rim, *, timeout=False):
	d = geometry(Q5)
	start = project(d, (0, 0, 17322))
	def actual(x, y, z):
		return [140+h-s for h, s in zip(project(d, (x, y, z)), start)]
	a.set(MAP, PRIOR+bytes(350))
	r = Runtime(a, limit=17500)
	if timeout:
		r.line("M84 S1")
	r.line("G28")
	require(r.call("attach", MAP, grid, rim, r.now))
	require(r.submit("G33") and r.state()[0] == LEVEL)
	contacts = []
	heights = [0]*(grid*grid)
	for n in range(grid*grid):
		x, y, index = point(grid, rim, n)
		heights[index] = value = 10+(x-y)//800
		contacts.append(actual(x, y, 1480+value))
	high = False
	k = 0
	last = None
	while r.state()[0] == LEVEL:
		active = k < len(contacts) and r.axes[:3] == contacts[k]
		if high and not active:
			k += 1
			require(a.memory(MAP, 342) == PRIOR and a.memory(MAP+684, 4) == bytes(4))
		high = active
		require(r.n < 480000 and r.tick(r.raw() | (8 if active else 0)), k, r.state(), r.axes)
		if timeout and r.state()[4]:
			last = r.now
	require(r.state()[0] == REMOVE and k == grid*grid and r.axes[:3] == actual(0, 0, 1880))
	require(a.memory(MAP+342, 4+2*k) == pack(f"<HH{k}h", grid, rim, *heights))
	require(not r.position()[10] and not r.call("resume", r.now))
	return r, actual, last


def complete(a, grid=13, rim=89):
	r, actual, _ = surveyed(a, grid, rim)
	require(not r.call("detach", 8, r.now) and r.call("detach", 0, r.now))
	require(r.position()[2] == 1870*125 and r.position()[10])
	r.line("G1 Z5 F1200")
	require(r.axes[:3] == actual(0, 0, 410))
	r.line("G28")
	require(r.axes == [140, 140, 140, 0] and r.position()[2] == 17312*125)
	r.line("G1 Z200")
	require(r.axes[:3] == actual(0, 0, 16010))
	print("PASS G28 G33 removal, corrected descent and re-home,", grid*grid, "contacts,", r.n, "events")


def delayed_start(a):
	for command, end in (("M84 S1", 10), ("M18 S1", -1)):
		for age in (999, 1000, 1001, 1500):
			a.set(MAP, PRIOR+bytes(350))
			r = Runtime(a, now=0xfffffa00)
			r.line(command)
			r.line("G28")
			home = r.now
			require(r.advance(500000) and r.call("attach", MAP, 5, 89, r.now))
			require(r.submit("G33", end=False) and r.advance((age-500)*1000))
			require(r.now < home and (r.now-home) & 0xffffffff == age)
			if age == 1500:
				require(not r.position()[10])
			if age < 1000:
				require(r.call("byte", r.now, end) and r.state()[0] == LEVEL)
				require(r.tick() and r.state()[4] == 7)
			else:
				require(not r.call("byte", r.now, end) and r.state()[2] == NOT_HOMED)
				r.stopped(POSITION)
				require(a.memory(MAP, 692) == PRIOR+bytes(350))
	print("PASS G33 timeout across clock wrap, M84 and M18, newline and EOF")


def delayed_removal(a):
	r, _, last = surveyed(a, 5, 89, timeout=True)
	require(last is not None and 0 < r.now-last < 20)
	# Replay the same completed survey. Only the time of removal varies.
	state, completed = a.memory(RUN, 4096), a.memory(MAP, 692)
	for age in (999, 1000, 1001, 1500):
		a.set(RUN, state)
		test = copy(r)
		ok = test.advance((last+age-r.now)*1000, steady=True)
		if age < 1000:
			require(ok and not test.call("detach", 8, test.now))
			require(test.call("detach", 0, test.now) and test.position()[10])
			# Removal cannot grant another full second without motion.
			require(test.advance(1000) and not test.submit("G1 X1"))
		else:
			require(not test.call("detach", 0, test.now))
		test.stopped(POSITION)
		require(test.state()[2] == NOT_HOMED and a.memory(MAP, 692) == completed)
	a.set(RUN, state)
	require(not r.call("stop", CANCEL, 0) and not r.call("detach", 0, r.now))
	r.stopped(CANCEL)
	require(a.memory(MAP, 692) == completed)
	print("PASS G33 last-step timeout, late removal and cancellation preserve the complete standalone map")


def run():
	arm = Algorithms("native-g33", *UNITS)
	failure_cases(arm)
	complete(arm)
	current = Algorithms("native-g33-timeout", *UNITS, revision=14)
	delayed_start(current)
	delayed_removal(current)


if __name__ == "__main__":
	run()
