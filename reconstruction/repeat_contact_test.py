# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Replay the two DEV-14 hardware traces with synthetic switch levels."""
from unittest.mock import patch

from unicorn import UC_HOOK_CODE
from diagnostic_f103 import check
from firmware_f103 import images
from reference_boundary_test import shutdown
import reference_test as ref
from two_pass_test import Prehome, PrehomeBoard, finish
from usb_client import validate
from usb_f103 import unpack_slot

FIRST = [2912, 2912, 2463]
SECOND = [3585, 3842, 3841]


class Contact(Prehome):
	def switches(self):
		super().switches()
		# Model the two shorter repeat counts as contacts at step 159.
		# The original USB trace contains no individual pin samples.
		if self.stage == 2 and self.counts[2] == [159]*3:
			self.contacts |= self.pair

	def contact_at_tick(self, slot, mask, pattern):
		# Override one switch only at the scheduled sample. Before the
		# first sample the fast poll has already seen both contacts.
		_, syms = unpack_slot((self.output/(slot+".elf")).read_bytes(), slot)
		tick = syms["q5_reference_tick"] & ~1
		self.samples = []

		def read(u, pc, width, context):
			if self.stage != 2 or self.counts[2][2] < 159:
				return
			at = len(self.samples)
			check(at < len(pattern))
			if pattern[at]:
				self.contacts |= mask
			else:
				self.contacts &= ~mask
			self.samples.append(self.contacts)

		self.u.hook_add(UC_HOOK_CODE, read, begin=tick, end=tick)


def board(raw, names, slot, pair):
	with patch.object(ref.board, "IDENTITY", PrehomeBoard.identity):
		b = Contact(raw, names, "LOWER", None).boot(slot)
	b.put(ref.RCC+0x24, 1 << 29, 4)
	ref.board.profile(b, b"grid=10\n", jobs=0)
	b.sensors.inputs.update({10: 3943, 11: 3940})
	b.pair = pair
	b.observe(slot)
	return b


def verify(raw, slots, names):
	for slot, data in slots.items():
		validate(slot, data, "dev-14")
	other = ref.slot_b(raw, slots["B"])
	# The eighth tick after a latched pulse is already observation 9.
	# Closing on its last three ticks is too late. In the last case
	# contact holds through the first tick and the stop needs one more tick.
	for slot, mask, pattern, windows in (
		("A", 1, (0,)*8, 3248),
		("B", 2, (0, 1, 1, 0, 1, 1, 0, 1), 3248),
		("A", 2, (0, 0, 0, 0, 0, 1, 1, 1), 3248),
		("B", 1, (1,)+(0,)*8, 3249),
	):
		b = board(raw if slot == "A" else other, names, slot, 3)
		b.distance = FIRST.copy()
		b.contact_at_tick(slot, mask, pattern)
		rows = ref.checked(b, "UNSTABLE", full=True)
		check(b.samples == [(3 if i == 0 else 7) & (7 if high else ~mask)
			for i, high in enumerate(pattern)])
		check(b.counts == [FIRST, [160]*3, [159, 159, 160], [0]*3, [0]*3])
		check([bits for phase, _, bits, _ in b.groups if phase == 2] == [7]*159+[4])
		check(b.turns == [True, False, True] and b.line is None)
		check(rows[-2].startswith(f"WINDOWS {windows} ") and rows[-1] == "ABORT GROUPS 3232 LOCKED RESET")
		shutdown(b, 101)
		print("PASS", slot, "XY"[mask-1], pattern, windows, "windows, 3232 groups, no alignment", flush=True)
	b = board(raw, names, "A", 5)
	finish(b, SECOND, repeat=(159, 160, 159))
	check(len(b.groups) == 4988 and len(b.sensors.samples)-b.active_start == 5003*32)
	shutdown(b, 155)
	print("PASS DEV-14 second run, 5003 windows, 4988 groups, 640 planned steps per tower", flush=True)


if __name__ == "__main__":
	verify(*images(True, revision=14))
