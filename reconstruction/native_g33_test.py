# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""G28, G33, probe removal and compensated travel on a numerical Q5."""
from struct import pack, unpack

from machine import SRAM, require
from native_delta_test import Q5, geometry, project
from native_executor_test import Runtime, UNITS, LEVEL, REMOVE, PROBE, CANCEL, TEMPERATURE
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


def complete(a, grid=13, rim=89):
	d = geometry(Q5)
	start = project(d, (0, 0, 17322))
	def actual(x, y, z):
		return [140+h-s for h, s in zip(project(d, (x, y, z)), start)]
	a.set(MAP, PRIOR+bytes(350))
	r = Runtime(a, limit=17500)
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
	while r.state()[0] == LEVEL:
		active = k < len(contacts) and r.axes[:3] == contacts[k]
		if high and not active:
			k += 1
			require(a.memory(MAP, 342) == PRIOR and a.memory(MAP+684, 4) == bytes(4))
		high = active
		require(r.n < 480000 and r.tick(r.raw() | (8 if active else 0)), k, r.state(), r.axes)
	require(r.state()[0] == REMOVE and k == grid*grid and r.axes[:3] == actual(0, 0, 1880))
	require(a.memory(MAP+342, 4+2*k) == pack(f"<HH{k}h", grid, rim, *heights))
	require(not r.position()[10] and not r.call("resume", r.now))
	require(not r.call("detach", 8, r.now) and r.call("detach", 0, r.now))
	require(r.position()[2] == 1870*125 and r.position()[10])
	r.line("G1 Z5 F1200")
	require(r.axes[:3] == actual(0, 0, 410))
	r.line("G28")
	require(r.axes == [140, 140, 140, 0] and r.position()[2] == 17312*125)
	r.line("G1 Z200")
	require(r.axes[:3] == actual(0, 0, 16010))
	print("PASS G28 G33 removal, corrected descent and re-home,", k, "contacts,", r.n, "events")


def run():
	arm = Algorithms("native-g33", *UNITS)
	failure_cases(arm)
	complete(arm)


if __name__ == "__main__":
	run()
