# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Synthetic G-code to validated travel. No execution backend or printer."""
from struct import pack, unpack

from machine import SRAM, require
from native_delta_test import setup, DELTA, POS, MACHINE
from native_gcode_test import READER, PENDING, COMMAND, numbered
from native_model import Algorithms
from native_path_test import SEG, reference

STATE, TRAVEL = SRAM+0x2000, SRAM+0x2100
PATH = TRAVEL+44
MODAL, LINE, NOT_HOMED, LIMIT, COLD, FORMAT = range(1, 7)


def run():
	arm = Algorithms("travel", "path", "delta", "survey", "travel", "gcode")
	d = setup(arm)
	total = pieces = 0

	def apply(data, want, *, warm=0, e=0):
		nonlocal total, pieces
		total += 1
		line = data.encode() if isinstance(data, str) else data
		for byte in line:
			require(arm.call("read_code", READER, byte) == PENDING)
		require(arm.call("read_code", READER, 10) == COMMAND, data)
		original = arm.memory(STATE, 44)
		got = arm.call("travel", TRAVEL, STATE, READER, DELTA, 0, warm, limit=5000000)
		require(want == got and arm.memory(STATE, 44) == original, data, got, want)
		ready, path, steps = unpack("<IIi", arm.memory(TRAVEL+140, 12))
		require(steps == e and ready == (got in (MODAL, LINE)), data, steps, e, ready)
		if not ready:
			require(not arm.call("commit_travel", STATE, TRAVEL) and not arm.call("path_next", PATH, SEG))
			require(arm.memory(STATE, 44) == original)
			return
		next_state = arm.memory(TRAVEL, 44)
		if path:
			require(not arm.call("commit_travel", STATE, TRAVEL), "premature commit")
			def xyz(snapshot):
				return tuple(round(v/125) for v in unpack("<3i", snapshot[:12]))
			a, b = xyz(original), xyz(next_state)
			feed, acc = unpack("<II", next_state[28:36])
			for segment in reference(d, a, b, feed, acc, 0):
				require(arm.call("path_next", PATH, SEG) == 1)
				require(unpack("<3iI", arm.memory(SEG, 16)) == segment)
				pieces += 1
			require(not arm.call("path_next", PATH, SEG))
		require(arm.call("commit_travel", STATE, TRAVEL) and arm.memory(STATE, 44) == next_state)
		require(not arm.call("commit_travel", STATE, TRAVEL))
		return unpack("<7i3I4B", next_state)

	apply("G1 X1", NOT_HOMED)
	apply("G92 X0", NOT_HOMED)
	apply("G28", 0)
	arm.set(POS, pack("<3i", 0, 0, 800))
	require(arm.call("locate", STATE, DELTA, MACHINE, POS))
	v = apply(numbered(1, "G1 X10.125 Y-2.25 F600"), LINE)
	require(v[:3] == (101250, -22500, 100000) and v[7] == 600)
	require(apply("G92 X0 Y0 E500", MODAL)[3:7] == (-101250, 22500, 0, 5000000))
	require(apply("G0 X-10.125 Y2.25", LINE)[:3] == (0, 0, 100000))
	apply("G91", MODAL)
	require(apply("G1 Z0.0040", MODAL)[2] == 100040)
	require(apply("G1 Z0.0040", LINE)[2] == 100080)
	apply("G20", MODAL)
	v = apply("G1 X1 Y-.5 F30", LINE)
	require(v[:2] == (254000, -127000) and v[7] == 762)
	apply("G21", MODAL)
	apply("G90", MODAL)
	apply("G92 X25.4 Y-12.7 E0", MODAL)
	apply("G1 E1", COLD)
	apply("G1 X4 E1", COLD)
	apply("G1 X4 E1", LINE, warm=1, e=367)
	apply("M83", MODAL)
	apply("G1 E-.25", LINE, warm=1, e=-92)
	apply("M82", MODAL)
	apply("G1 E0", LINE, warm=1, e=-275)
	for line in ("G1 Z-0.0001", "G1 X106", "G1 X100 Y100", "G0 Z230", "G0 F0", "G0 F12001",
			"G1 E2001", "G1 E214748.3647"):
		apply(line, LIMIT, warm=1)
	for line in ("G1 X1 A1", "G92 F120", "G90 X0", "M83 E1"):
		apply(line, FORMAT)
	apply("M104 S210", 0)
	apply("G1 X-60 Y40 Z205", LINE)
	apply("G1 X60 Y40", LIMIT)
	require(apply("G1 Z20", LINE)[:3] == (-600000, 400000, 200000))
	print(f"PASS {total} synthetic commands, {pieces} segments, origins, units, tiny moves, cold E and failed commits")


if __name__ == "__main__":
	run()
