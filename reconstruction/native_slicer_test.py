# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Synthetic Q5 slicer patterns in a read-only FAT32 model. No machine access."""
from math import cos, radians, sin
from pathlib import Path
from struct import pack, unpack

from build import SRC
from machine import SRAM, require
from native_delta_test import Q5, MACHINE, DELTA, POS, geometry, machine, project, setup
from native_executor_test import UNITS, Runtime, PAUSE, PARAMETER, POSITION, TEMPERATURE, STOP, DONE
from native_model import Algorithms
from native_preview_test import VIEW, FILE, RUNNING, HELD, FINISHED, REJECTED
from native_program_file_test import STREAM, disk, install, padded
from native_saved_heat_test import SAVED_TOOL
from native_temperature_test import BED, TOOL
from native_travel_test import STATE, TRAVEL, MODAL, LINE, NOT_HOMED, LIMIT, COLD

GAIN = SRAM+0x1000

# Original test data for the Q5 forms used by Cura and OrcaSlicer.
# Use the same nonzero radius and height at both ends of each arc.
ABSOLUTE = (
	b"G21\nG90\nM82\nM107 T0\nG28\nM104 S200\nM140 S60\nM190 S60\nM109 S200\n"
	b"G92 E0\nG0 E2.6 F220\nG92 E0\nM106 S230\nG1 X-97.5 Y0 Z0.45 F2850\n"
	b"G3 X0 Y-97.5 I97.5 Z0.45 E36 F410\nG92 E0\nG4 P300\nG0 Z9 E-1\n"
	b"G1 X0 Y-82 Z3 E0 F2300\nM107\nM400\n")
RELATIVE = (
	b"M117 Starting model\nM83\nM107\nG28\nM140 S60\nM190 S60\nM104 S200\nM109 S200\n"
	b"G92 E0\nG1 X-97.5 Y0 Z0.25 F3900\nG3 X0 Y-97.5 I97.5 Z0.25 E37 F450\nG0 Z1.1\nG92 E0.0\n")
END = b"G92 E1\nG1 E-1 F320\nM104 S0\nM140 S0\nG28 X0 Y0\nM84\n"


def programs(a):
	a.set(MACHINE, machine(Q5))

	def start(data, tool=SAVED_TOOL):
		prefix, arc = data.split(b"G3 ", 1)
		data = padded(prefix, 510)+b"G3 "+arc
		require(install(a, data, (5, 9)))
		a.set(GAIN, pack("<10i", *(tool+BED)))
		require(a.call("preview_with_heat", VIEW, MACHINE, FILE, 10, 0, STREAM, GAIN))
		return len(data)

	def until(state):
		for _ in range(250):
			got = a.call("preview_batch", VIEW, 512, limit=8000000)
			if got != RUNNING:
				break
		p = unpack("<14I3i", a.memory(VIEW, 68))
		x = unpack("<8I", a.memory(VIEW+108, 32))
		require(got == state and not disk(a)[3], state, p, x)
		if got in (FINISHED, REJECTED):
			require(x[0] == (DONE if got == FINISHED else STOP) and not x[7])
			require(unpack("<4I", a.memory(VIEW+108+100+24, 16)) == (0, 0, 0, 0))
		return p, x

	for start_code, expected, steps in (
			(ABSOLUTE, 27, (37250, 52984, 55480, 15634)), (RELATIVE, 20, (36798, 52532, 55512, 13946))):
		relative = start_code == RELATIVE
		job = start_code+(b"M400 U1\n" if relative else b"")+END
		if relative:
			job = job.replace(b"M84\n", b"M18 S180\n")
		length = start(job)
		if relative:
			p, x = until(HELD)
			require(x[0] == PAUSE and x[6] == 14 and p[10] == 13579)
			require(a.call("preview_continue", VIEW))
		p, x = until(FINISHED)
		require(p[6] == length and p[7:11] == steps and x[6] == expected, p, x)
		d = geometry(Q5)
		require(p[14:] == tuple(d[9+i]-160 for i in range(3)), p)
		print("PASS Q5 file", "relative" if relative else "absolute", "commands", x[6],
			"events", p[2], "simulated ms", p[3]+p[4]//1000, "steps", steps)

	# Lose the tight thermal hold with the original synthetic gains.
	# Also reject a slicer that requests further E after M104 S0.
	start(ABSOLUTE+END, TOOL)
	p, x = until(REJECTED)
	require(x[1] == TEMPERATURE and x[6] == 15 and 0 < p[10] < 15634, x, p)
	start(RELATIVE+b"M104 S0\n"+END)
	p, x = until(REJECTED)
	require(x[1:3] == (POSITION, COLD) and x[6] == 16 and p[10] == 13579, p, x)
	a.set(GAIN, bytes(40))
	for address in (0, GAIN):
		require(not a.call("preview_with_heat", VIEW, MACHINE, FILE, 10, 0, STREAM, address))
		require(a.call("preview_batch", VIEW, 1) == REJECTED)
	print("PASS reject missing gains, bad gains, lost temperature hold and E with the heater off")


def controls(a):
	for line in ("M107 T1", "M107 P1 T0", "M106 T0", "M400 U2", "M400 U1 P1", "M18 S-1", "M84 S1.5"):
		r = Runtime(a)
		require(not r.submit(line))
		r.stopped(PARAMETER)
	r = Runtime(a, now=0xfffff500)
	r.line("G28")
	r.line("M106 P0 S185")
	require(r.state()[7] == 185)
	r.line("M107 T0")
	require(not r.state()[7])
	r.line("M18 S1")
	r.line("G4 P900")
	require(r.position()[10])
	r.line("G1 Z215 F90")
	require(r.position()[10])
	r.line("M84 S0")
	r.line("G4 P1100")
	require(r.position()[10])
	r.line("M84 S1")
	r.line("G4 P1000")
	require(not r.position()[10] and not r.submit("G1 Z214"))
	r.stopped(POSITION)
	print("PASS single fan, pause arguments, inactivity at wrap, during motion and after dwell")


def lifts(a):
	d = setup(a)
	require(a.call("rehome_lift", TRAVEL, STATE, DELTA, 0, 1800) == NOT_HOMED)
	count = 0
	for radius in (0, 20, 72, 98, 104):
		for angle in range(0, 360, 15):
			point = (round(80*radius*cos(radians(angle))), round(80*radius*sin(radians(angle))), 40)
			towers = project(d, point)
			require(towers)
			a.set(POS, pack("<3i", *point))
			require(a.call("locate", STATE, DELTA, MACHINE, POS))
			before = a.memory(STATE, 44)
			maximum = max(d[9+i]+d[12+i]-towers[i] for i in range(3))
			out = a.call("rehome_lift", TRAVEL, STATE, DELTA, 0, 1800, limit=5000000)
			require(before == a.memory(STATE, 44))
			if maximum <= d[-1]+160:
				require(out == MODAL)
				continue
			require(out == LINE, radius, angle)
			next_xyz = unpack("<3i", a.memory(TRAVEL, 12))
			rise = maximum-d[-1]
			require(next_xyz == (point[0]*125, point[1]*125, (point[2]+rise)*125))
			require(a.memory(TRAVEL+12, 32) == before[12:])
			require(unpack("<IIi", a.memory(TRAVEL+140, 12)) == (1, 1, 0))
			require(all(towers[i]+rise <= d[9+i]-160 for i in range(3)))
			count += 1
	require(count and a.call("rehome_lift", TRAVEL, STATE, DELTA, 0, 0) == LIMIT)
	require(not a.call("commit_travel", STATE, TRAVEL))
	print("PASS 120 low positions with", count, "checked vertical lifts and no extra E")


def run():
	here = Path(__file__).parent
	a = Algorithms("slicer", *UNITS, "preview", "program_file",
		extra=(SRC/"sd_file.c", SRC/"sd_fat.c", here/"native_card_fixture.c", here/"native_preview_fixture.c"))
	lifts(a)
	controls(a)
	programs(a)


if __name__ == "__main__":
	run()
