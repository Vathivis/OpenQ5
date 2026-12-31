"""Check the first contact limits in ARM code without a board, pin driver or serial port."""
from struct import pack, unpack

from machine import SRAM, require
from native_delta_test import Q5, MACHINE, DELTA, POS, geometry, machine
from native_model import Algorithms

STATE, STEP = SRAM+0x800, SRAM+0x880
PROBE = 8
ORIGIN = (0, 0, 16682)


def run():
	arm = Algorithms("center-check", "center", revision=15)

	def fields():
		return unpack("<9I", arm.memory(STATE, 36))

	def error(result, expected):
		actual = arm.memory(result, 24).split(b"\0")[0].decode("ascii") if result else ""
		require(actual == expected, actual, expected, fields())

	def setup(profile=Q5, point=ORIGIN, expected="", request=True):
		arm.set(MACHINE, machine(profile))
		arm.set(DELTA, pack("<17i", *geometry(profile)))
		arm.set(POS, pack("<3i", *point))
		arm.set(STATE, b"\xff"*36)
		arm.call("center_setup", STATE, DELTA, MACHINE)
		require(fields()[1:] == (0,)*8, "Stale contact or request")
		if request:
			arm.set(STATE+4, pack("<I", 1))
		error(arm.call("center_start", STATE, POS), expected)
		require(fields()[2] == int(not expected), "Incorrect phase")

	def tick(raw, mask=0, expected=""):
		arm.set(STEP, b"\xff"*4)
		error(arm.call("center_tick", STATE, raw, STEP), expected)
		require(arm.memory(STEP, 4) == pack("<I", mask), "Unexpected pulse", fields())

	def seed(down):
		setup()
		# Skip the long open part of the approach. The board test counts
		# every physical pin edge of the nominal descent and return.
		arm.set(STATE+12, pack("<I", down))

	def contact(down):
		seed(down)
		for _ in range(3):
			tick(PROBE)
		require(fields()[2:6] == (2, down, 0, 16682-down), fields())

	for changed in (dict(length=(105000, 105000, 218530)), dict(probe=(0, 0, 18501)),
			dict(probe=(1, 0, 18500)), dict(probe=(0, 1, 18500)),
			dict(offset=(26, 19, 0)), dict(lift=1)):
		setup(Q5 | changed, expected="CENTER ORIGIN")
	for point in ((1, 0, 16682), (0, 1, 16682), (0, 0, 16681), (0, 0, 16683)):
		setup(point=point, expected="CENTER ORIGIN")
	setup(request=False, expected="CENTER ORIGIN")
	for bit in (1, 2, 4, 9, 16):
		seed(15202)
		tick(bit, expected="CENTER SWITCH")
	seed(15041)
	tick(PROBE, expected="CENTER EARLY")
	seed(15241)
	tick(0, 7)
	seed(15242)
	tick(0, expected="CENTER MISS")
	for count in (15042, 15202, 15242):
		contact(count)
		tick(PROBE, 7)
		arm.set(STATE+16, pack("<I", count-3))
		for _ in range(3):
			# Simulate a step driver acknowledging exactly the requested mask.
			tick(0, 7)
			arm.set(STATE+16, pack("<I", fields()[4]+1))
		tick(0)
		require(fields()[2] == 3 and fields()[3] == fields()[4], "Return failed")
		tick(0, expected="CENTER STATE")
	seed(15202)
	error(arm.call("center_poll", STATE, PROBE), "")
	for raw in (0, 0, PROBE, 0, 0, PROBE, PROBE, PROBE):
		tick(raw)
	require(fields()[2] == 2 and fields()[7] == 8, "Last permitted contact did not settle")
	seed(15202)
	for raw in (PROBE, 0, PROBE, 0, PROBE, 0, PROBE, PROBE):
		tick(raw)
	tick(PROBE, expected="CENTER BOUNCE")
	contact(15202)
	arm.set(STATE+16, pack("<I", 159))
	tick(PROBE, 7)
	arm.set(STATE+16, pack("<I", 160))
	tick(PROBE, expected="CENTER STUCK")
	contact(15202)
	for _ in range(3):
		tick(0, 7)
	tick(PROBE, expected="CENTER RECONTACT")
	print("PASS ARM center origin, contact limits, latch, stationary settling, release and return")


if __name__ == "__main__":
	run()
