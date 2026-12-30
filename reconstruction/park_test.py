# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Run the one-pass DEV-10 cycle on GPIO edges from both linked ARM images."""
import sys
from unittest.mock import patch

from bench_client import check_reference
from diagnostic_f103 import check
from firmware_f103 import INDEPENDENT, images
import reference_test as ref

IDENTITY = "FIRMWARE_NAME:OpenQ5 F103 DEV-10"


class ParkBoard(ref.ReferenceBoard):
	def boot(self, name="A"):
		with patch.object(ref, "IDENTITY", IDENTITY), patch.object(ref, "REFERENCE", INDEPENDENT):
			return super().boot(name)


def success(raw, slots, names):
	b = ref.fixture(raw, names, timer=True)
	check(b.send() == ["CHECKING LOCKED", "DONE TIMER 0 LOCKED RESET"])
	check(b.watch == ref.WATCHDOG and not b.refresh and not b.edges and not b.enabled and not b.heat)
	for slot, distance in (("A", [400, 1000, 160]), ("B", [640, 1280, 320])):
		if slot == "A":
			b = ref.fixture(raw, names)
		else:
			with patch.object(ref.board, "IDENTITY", IDENTITY):
				b = ref.Reference(ref.slot_b(raw, slots[slot]), names, "LOWER", "noise").boot(slot)
			b.put(ref.RCC+0x24, 1 << 29, 4)
			ref.board.profile(b, b"grid=13\nrim=89\n", jobs=0)
			b.sensors.inputs.update({10: 3944, 11: 3936})
			b.dry_clock = 12000000
		for command in ("G28", "G1 Z10", "M104 S100", "BENCH DESCEND", "BENCH REFERENCE 1", "BENCH BED"):
			b.expect(command, "Error:Command disabled")
		b.distance = distance.copy()
		rows = ref.checked(b, back_us=5000)
		check(b.turns == [True, False] and b.counts == [distance, [800]*3, [0]*3, [0]*3], b.counts)
		check(b.distance == [800]*3 and not b.contacts)
		expected = [(0, sum(1 << i for i in range(3) if n < distance[i])) for n in range(max(distance))]
		check([(phase, mask) for phase, _, mask, _ in b.groups] == expected+[(1, 7)]*800)
		n = max(distance)+800
		check(len(b.refresh) == n//32 and b.clock-b.refresh[-1] < 960000)
		check(len(b.sensors.samples)-b.active_start == 32*(n+7))
		check_reference(rows[6:11], rows[11], (26, 18, 0), "dev-10")
		print("PASS slot", slot, "independent stops", distance, "then", b.counts[1], "down", n, "groups", flush=True)


def faults(raw, names, *, full=False, debounce=False):
	limits = () if full else (
			(None, "X LIMIT", [641, 320, 100], 0, [640, 320, 100]),
			(None, "Y LIMIT", [64, 1281, 160], 0, [64, 1280, 160]),
			(None, "Z LIMIT", [200, 240, 321], 0, [200, 240, 320]))
	for fault, reason, distance, phase, counts in limits+(
			("stuck", "NO RELEASE", [56, 48, 30], 1, [160]*3),
			("lost contact", "LOST CONTACT", [56, 48, 30], 0, [38, 38, 30]),
			("recontact", "RECONTACT", [56, 48, 30], 1, [12]*3),
			("bounce", "UNSTABLE", [56, 48, 30], 0, [37, 37, 30] if debounce else [30]*3)):
		b = ref.fixture(raw, names, fault)
		b.distance = distance
		ref.checked(b, reason, back_us=5000)
		check(b.stage == phase and b.counts[phase] == counts, fault, b.counts)
	print("PASS stuck, lost, repeated and unstable contact", flush=True)


class LateStop(ref.Reference):
	def switches(self):
		super().switches()
		if self.stage == 1 and self.counts[1][2] == 799:
			self.contacts |= 8


def final_stop(raw, names):
	# A probe signal on the penultimate downward step must suppress
	# the last step. This run also makes X the last tower to close.
	with patch.object(ref, "Reference", LateStop):
		b = ref.fixture(raw, names)
		b.distance = [320, 96, 50]
		ref.checked(b, "PROBE", back_us=5000)
		check(b.counts == [[320, 96, 50], [799]*3, [0]*3, [0]*3] and b.reset_pending)
	print("PASS probe after 799 of 800 downward pulses, last group withheld and outputs locked", flush=True)


def interlocks(raw, names, model=ParkBoard, identity=IDENTITY):
	with patch.object(ref.descent, "Descent", model):
		ref.descent.serial_sampling(raw, names)
		ref.descent.coexistence(raw, names, sensing=True, motion="REFERENCE")
	with patch.object(ref.sensing, "Window", ref.Reference), patch.object(ref.sensing, "IDENTITY", identity):
		ref.sensing.locked(raw, names)


def verify(raw, slots, names):
	interlocks(raw, names)
	with patch.object(ref, "IDENTITY", IDENTITY), patch.object(ref.Reference, "output", INDEPENDENT):
		ref.host_checks(raw, names, "dev-10")
		success(raw, slots, names)
		faults(raw, names)
		final_stop(raw, names)
		ref.blocked(raw, names)
		ref.active_stops(raw, names)


if __name__ == "__main__":
	check(len(sys.argv) == 1)
	verify(*images(True, revision=10))
