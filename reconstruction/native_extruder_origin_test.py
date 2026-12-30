# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Exercise an E-only coordinate reset before homing in the DEV-14 ARM interpreter."""
from machine import require
from native_executor_test import Runtime, UNITS, POSITION, SYNTAX
from native_model import Algorithms
from native_travel_test import NOT_HOMED, LIMIT, COLD


def reset_e(r, command, expected):
	before = r.position()
	pulses, heat = r.steps.copy(), r.heat()
	require(not before[10])
	r.line(command)
	require(r.position() == before[:6]+(expected,)+before[7:], command, r.position())
	require(r.heat() == heat and r.steps == pulses and not r.state()[4], command, r.steps)


def blocked(r, command, detail):
	steps = r.steps.copy()
	before = r.position()[:7]
	require(not r.submit(command), command)
	r.stopped(POSITION)
	require(r.state()[2] == detail and r.steps == steps and r.position()[:7] == before, command)


def handoff(arm):
	r = Runtime(arm)
	r.line("G20")
	reset_e(r, "G92 E-1", -254000)
	r.line("M83")
	r.line("G28")
	require(r.position()[6] == -254000 and r.position()[10:] == (1, 0, 1, 1))
	towers = r.steps[:3]
	r.line("M109 S200")
	r.line("M221 S50")
	r.line("G1 E1")
	# The half step left by 9321/2 carries to the first whole step
	# after another reset. The datum itself is never scaled by flow.
	require(r.position()[6] == 0 and r.steps == towers+[4660] and r.axes[3] == 4660)
	r.line("G92 E0")
	r.line("G1 E0.0002")
	require(r.position()[6] == 51 and r.steps == towers+[4661] and r.axes[3] == 4661)

	r = Runtime(arm)
	r.line("M82")
	r.line("G91")
	reset_e(r, "G92 E-1", -10000)
	r.line("G28")
	r.line("M109 S200")
	r.line("G1 E1")
	require(r.position()[6] == 0 and r.steps[3] == 367)
	r.line("G90")
	r.line("G1 E1")
	require(r.position()[6] == 10000 and r.steps[3] == 734)


def run():
	arm = Algorithms("extruder_origin", *UNITS, revision=14)
	handoff(arm)
	r = Runtime(arm)
	reset_e(r, "G92 E214748.3647", 2147483647)
	require(not r.submit("G92 E214748.3648"))
	r.stopped(SYNTAX)
	require(not any(r.steps))
	r = Runtime(arm)
	r.line("G28")
	r.line("M84 S1")
	r.line("G4 P1100")
	reset_e(r, "G92 E1", 10000)
	blocked(r, "G1 E1", NOT_HOMED)
	r = Runtime(arm)
	r.line("M83")
	for cmd, e in (("G92 E0", 0), ("G92 E1.25", 12500), ("G92 E-1.25", -12500)):
		reset_e(r, cmd, e)
	r.line("G20")
	reset_e(r, "G92 E1", 254000)
	reset_e(r, "G92 E-8400", -2133600000)
	reset_e(r, "G92 E8400", 2133600000)
	blocked(r, "G92 E8400.0001", LIMIT)
	for cmd in ("G92", "G92 X0", "G92 E0 X0", "G92 Y0 E0", "G92 E0 Z0", "G92 E1 F300",
			"G92 E1 I0", "G0 X0", "G1 Z0.2", "G2 I1", "G3 J1", "G1 E0"):
		r = Runtime(arm)
		reset_e(r, "G92 E0", 0)
		blocked(r, cmd, NOT_HOMED)
	for cmd in ("G92 E", "G92 E1 E2"):
		r = Runtime(arm)
		require(not r.submit(cmd))
		r.stopped(SYNTAX)
		require(not any(r.steps))
	r = Runtime(arm)
	r.line("M109 S200")
	reset_e(r, "G92 E1", 10000)
	blocked(r, "G1 E2", NOT_HOMED)
	r = Runtime(arm)
	reset_e(r, "G92 E1", 10000)
	r.line("G28")
	blocked(r, "G1 E2", COLD)
	# Relative mode changes the next move, never the meaning of G92.
	# Truncate each endpoint separately at 367 steps/mm.
	for mode, final, extrusion in (("M82", 15000, 550-458), ("M83", 27500, 1009-458)):
		r = Runtime(arm)
		r.line(mode)
		reset_e(r, "G92 E1.25", 12500)
		r.line("G28")
		require(r.position()[6] == 12500 and r.position()[10] and not r.steps[3])
		towers = r.steps[:3]
		r.line("M109 S200")
		r.line("G1 E1.5 F320")
		require(r.position()[6] == final and r.steps == towers+[extrusion], mode, r.steps)
		r.line("M104 S0")
		r.line("M84")
		reset_e(r, "G92 E-1.25", -12500)
		blocked(r, "G1 Z0.2", NOT_HOMED)
	print("PASS E reset before home and after M84, unit limits, timeout, cold lock, both modes and flow remainder")


if __name__ == "__main__":
	run()
