# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""DEV-19 cold sensor checks and first approach after an interrupted survey."""
from pathlib import Path
from struct import pack, unpack
from unittest.mock import patch

from bench_client import check_reference
import cold_window_test
import edge_geometry_test as geometry
import fast_board_test as fast
from firmware_f103 import EDGE_HOME, images
from machine import SRAM, require
from native_delta_test import DELTA, MACHINE, Q5, machine, setup
from native_model import Algorithms

HOME, TRACE = SRAM+0x800, SRAM+0xa00
BACK, ALIGN, FAILED = 3, 5, 7
RANGE, UNSTABLE = 4, 5
LIMIT = geometry.FIRST_ARRIVAL
ABSOLUTE, SPREAD = (25369, 25361, 25346), (11615, 11607, 11592)


def limits():
	fixture = Path(__file__).with_name("edge_home_fixture.c")
	arm = Algorithms("edge-limits", "grid_cycle", "grid_route", "level", "center", "homing", "path", "survey",
		"delta", extra=(fixture,), revision=19)
	setup(arm)

	def begin(limit=LIMIT):
		require(arm.call("home_begin", HOME, DELTA, MACHINE, limit) == 1)

	def seek(counts, *, stop=None, fault=RANGE, lose=(0, 0), scoped=True, repeat=False):
		begin()
		if scoped:
			require(arm.call("grid_home", HOME, DELTA, MACHINE) == 1)
		arm.set(TRACE, pack("<5I", *counts, *lose)+bytes(48))
		require(arm.call("fixture_edge", HOME, TRACE, int(repeat), limit=20000000) == 1, counts)
		result = unpack("<12I", arm.memory(TRACE+20, 48))
		emitted, bounds = result[:3], result[3:9]
		phase, reason, stable = result[9:]
		require(bounds == (ABSOLUTE+SPREAD if scoped else (0,)*6), bounds)
		if stop is None:
			require((phase, reason, emitted) == (ALIGN if repeat else BACK, 0, tuple(counts)), counts, result)
		else:
			expected = tuple(min(n, stop) for n in counts)
			require((phase, reason, emitted) == (FAILED, fault, expected), counts, result)
		return stable

	seek(geometry.ABORTED_SEEK)
	# Starting the generic planner again must discard the extension.
	seek(geometry.ABORTED_SEEK, scoped=False, stop=LIMIT)
	seek((LIMIT,)*3)
	require(not seek((LIMIT+1,)*3, stop=LIMIT))
	# A last-moment closure inhibits that tower but cannot grant extra travel.
	require(not seek((LIMIT+1, LIMIT+1, LIMIT-1), stop=LIMIT))
	seek((22617, 19006, 13763), stop=18000, fault=UNSTABLE, lose=(18000, 4))
	for axis in range(3):
		for first, cap in ((13763, ABSOLUTE[axis]), (10000, 10000+SPREAD[axis]), (100, LIMIT)):
			counts = [first]*3
			counts[axis] = cap
			seek(counts)
			counts[axis] += 1
			require(seek(counts, stop=cap) == 7^(1 << axis))
	# The earlier stable switch still bounds X after Y has arrived too.
	seek((24616, 19006, 13000), stop=24615)
	seek((180, 160, 140), repeat=True)
	seek((181, 160, 140), repeat=True, stop=180)
	begin(LIMIT-1)
	require(not arm.call("grid_home", HOME, DELTA, MACHINE))
	for override in (dict(radius=106899), dict(printable=104999), dict(rod=214099), dict(angle=(210001, 330000, 90000)),
			dict(radial=(0, 1, 0)), dict(adjust=(1, 0, 0)), dict(home=(30000, 29500, 30000))):
		arm.set(MACHINE, machine({**Q5, **override}))
		begin()
		require(not arm.call("grid_home", HOME, DELTA, MACHINE), override)
	print("PASS point 94, absolute and relative limits, missing, late and lost contacts, repeat and profile checks")


class Edge(fast.Fast):
	release_id = "dev-19"
	output = EDGE_HOME


def cold_pair(image):
	# The same pair that stopped DEV-18 on group 64 must leave the motors
	# running until normal completion on DEV-19. These are synthetic inputs.
	b, rows = fast.motion(image, "A", "difference")
	require(len(b.groups) == 1292 and rows[-1] == "DONE GROUPS 1292 LOCKED RESET", rows)
	require(rows[-2] == "WINDOWS 1307 SINGLE 0 MAXUS 350 D10 51 GUARD OK", rows)
	check_reference([*rows[6:11], rows[-2]], rows[-1], (26, 18, 0), b.release_id, limit=LIMIT)
	# Exercise the other channel order from before preflight through WATCH.
	b = fast.fixture(image, "B")
	b.sensors.inputs.update({11: 3952, 10: 3920})
	rows = b.send()
	require(rows == ["CHECKING LOCKED", "WINDOWS 160 SINGLE 0 MAXUS 350 D10 51 GUARD OK",
		"DONE TIMER 0 LOCKED RESET"], rows)
	require(not b.enabled and not b.edges and not b.heat and not b.erase and not b.program and b.reset_pending)
	print("PASS linked 5.1 C difference during motion and at preflight, WATCH and restart request", flush=True)


def verify(image):
	geometry.run()
	limits()
	cold_window_test.verify(image[1], revision=19)
	with patch.object(fast, "Fast", Edge), patch.object(fast, "IDENTITY", "FIRMWARE_NAME:OpenQ5 F103 DEV-19"):
		fast.verify(image)
		cold_pair(image)


if __name__ == "__main__":
	verify(images(True, revision=19))
