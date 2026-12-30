# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Drive independent endstops over the full Q5 profile on the linked DEV-11 slots."""
import sys
from unittest.mock import patch

from bench_client import check_reference
from diagnostic_f103 import check
from firmware_f103 import FULL_HOME, images
import park_test as park
import reference_test as ref

IDENTITY = "FIRMWARE_NAME:OpenQ5 F103 DEV-11"
# The input fixture has length 218.529 mm, no lift and 80 pulses/mm.
LIMIT = 218529*80//1000+160


class FullHomeBoard(ref.ReferenceBoard):
	def boot(self, name="A"):
		with patch.object(ref, "IDENTITY", IDENTITY), patch.object(ref, "REFERENCE", FULL_HOME):
			return super().boot(name)


def approach(b, distance, *, missing=False, release="dev-11"):
	b.distance = distance.copy()
	rows = ref.checked(b, "NO CONTACT" if missing else "OK", back_us=5000, full=True)
	up = [min(n, LIMIT) for n in distance]
	down = 0 if missing else 800
	check(b.counts == [up, [down]*3, [0]*3, [0]*3], b.counts)
	want = [(0, sum(1 << i for i in range(3) if n < up[i])) for n in range(max(up))]
	check([(phase, mask) for phase, _, mask, _ in b.groups] == want+[(1, 7)]*down)
	n = max(up)+down
	check(len(b.refresh) == n//32 and b.clock-b.refresh[-1] < 960000)
	if missing:
		check(b.turns == [True] and b.contacts == 3)
	else:
		check(b.turns == [True, False] and b.distance == [800]*3 and not b.contacts)
		check(len(b.sensors.samples)-b.active_start == 32*(n+7))
		check_reference(rows[6:11], rows[11], (26, 18, 0), release)
	print("PASS seek", up, "descent", b.counts[1], "groups", n, "us", b.clock-b.start_time,
		"watchdog refreshes", len(b.refresh), flush=True)


def travel(raw, names, *, missing=False):
	with patch.object(ref, "IDENTITY", IDENTITY), patch.object(ref.Reference, "output", FULL_HOME):
		b = ref.fixture(raw, names)
		distances = [LIMIT-140, LIMIT-50, LIMIT+1] if missing else [LIMIT-332, LIMIT, LIMIT-50]
		approach(b, distances, missing=missing)
		check(b.clock-b.start_time > 5*(1 << 24))


def verify(raw, slots, names, *, release="dev-11"):
	park.interlocks(raw, names, FullHomeBoard, IDENTITY)
	with patch.object(ref, "IDENTITY", IDENTITY), patch.object(ref.Reference, "output", FULL_HOME):
		ref.host_checks(raw, names, release)
		b = ref.fixture(raw, names, timer=True)
		check(b.send() == ["CHECKING LOCKED", "DONE TIMER 0 LOCKED RESET"])
		check(b.watch == ref.WATCHDOG and not b.refresh and not b.edges and not b.enabled and not b.heat)
		b = ref.fixture(raw, names)
		for command in ("G28", "G1 Z10", "M104 S100", "BENCH DESCEND", "BENCH REFERENCE 1", "BENCH BED"):
			b.expect(command, "Error:Command disabled")
		# All three contacts occur beyond the old per-tower limits.
		approach(b, [844, 1450, 558], release=release)
		with patch.object(ref.board, "IDENTITY", IDENTITY):
			b = ref.Reference(ref.slot_b(raw, slots["B"]), names, "LOWER", "noise").boot("B")
		b.put(ref.RCC+0x24, 1 << 29, 4)
		ref.board.profile(b, b"grid=13\nrim=89\n", jobs=0)
		b.sensors.inputs.update({10: 3944, 11: 3936})
		b.dry_clock = 12000000
		approach(b, [2490, 2380, 3210], release=release)
		check(b.clock-b.start_time > (1 << 24))
		park.faults(raw, names, full=True, debounce=release == "dev-12")
		park.final_stop(raw, names)
		ref.blocked(raw, names, panel_errors=True)
		ref.active_stops(raw, names)


if __name__ == "__main__":
	check(len(sys.argv) == 1)
	raw, slots, names = images(True, revision=11)
	verify(raw, slots, names)
	travel(raw, names)
	travel(raw, names, missing=True)
