# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Move the last contact across the two reads on the linked Q5 controller."""
import sys
from unittest.mock import patch

from bench_client import check_reference
from diagnostic_f103 import check
from firmware_f103 import CONTACT, FULL_HOME, images
import full_home_test as full
import reference_test as ref
from unicorn import UC_HOOK_CODE
from diagnostic_gpio import C
import usb_f103 as usb


class LateContact(ref.Reference):
	"""Change the modeled GPIO input after the planner's sample but before STEP."""
	late_stage = None

	def inject(self, directory, slot, mask, *, bounce=0, stage=0):
		_, syms = usb.unpack_slot((directory/(slot+".elf")).read_bytes(), slot)
		tick = syms["q5_reference_tick"] & ~1
		self.late, self.injected, self.sampling = mask, 0, False
		self.reopen, self.late_stage = bounce, stage

		def begin(u, pc, width, context):
			self.sampling = self.stage == self.late_stage
			if self.sampling and bounce and self.injected:
				if self.reopen:
					self.contacts &= ~self.injected
					self.reopen -= 1
				else:
					self.contacts |= self.injected

		self.u.hook_add(UC_HOOK_CODE, begin, begin=tick, end=tick)

	def switches(self):
		super().switches()
		if self.stage == self.late_stage:
			self.contacts &= ~(self.late & ~self.injected)

	def read(self, u, access, addr, width, value, context):
		super().read(u, access, addr, width, value, context)
		if addr == C+8 and getattr(self, "sampling", False):
			# The GPIO words for this sample already contain the old state.
			# The next read observes contact, without another rising edge.
			self.sampling = False
			for i in range(3):
				bit = 1 << i
				if self.distance[i] == 0 and self.late & bit and not self.injected & bit:
					self.injected |= bit
					self.contacts |= bit


IDENTITY = "FIRMWARE_NAME:OpenQ5 F103 DEV-12"


class ContactBoard(ref.ReferenceBoard):
	def boot(self, name="A"):
		with patch.object(ref, "IDENTITY", IDENTITY), patch.object(ref, "REFERENCE", CONTACT):
			return super().boot(name)


def late(raw, names, mask, distances, *, previous=False):
	directory = FULL_HOME if previous else CONTACT
	identity = full.IDENTITY if previous else IDENTITY
	with patch.object(ref, "Reference", LateContact), patch.object(ref, "IDENTITY", identity), \
			patch.object(LateContact, "output", directory):
		b = ref.fixture(raw, names)
		b.inject(directory, "A", mask)
		if previous:
			b.distance = distances.copy()
			rows = ref.checked(b, "NEW CONTACT", back_us=5000, full=True)
			check(b.counts == [distances, [0]*3, [0]*3, [0]*3] and len(b.groups) == 6327)
			check(rows[-2].startswith("WINDOWS 6331 "))
			print("PASS reproduced DEV-11 stop before the next Y edge", flush=True)
		else:
			full.approach(b, distances, release="dev-12")
		check(b.injected == mask)


def paired_contacts(raw, names):
	for mask, distances in (
		(3, [17, 17, 29]),
		(5, [23, 38, 23]),
		(6, [41, 31, 31]),
	):
		late(raw, names, mask, distances)


def settling(raw, names):
	# A late last contact, four open samples, then three closed samples
	# uses all eight checks. A fifth open sample must prevent reversal.
	with patch.object(ref, "Reference", LateContact), patch.object(ref, "IDENTITY", IDENTITY), \
			patch.object(LateContact, "output", CONTACT):
		for samples in (4, 5):
			b = ref.fixture(raw, names)
			b.inject(CONTACT, "A", 2, bounce=samples)
			b.distance = [2, 9, 1]
			rows = ref.checked(b, "OK" if samples == 4 else "UNSTABLE", back_us=5000)
			check(b.injected == 2 and b.counts[0] == [2, 9, 1])
			if samples == 4:
				check(b.counts[1] == [800]*3 and not b.contacts and rows[-2].startswith("WINDOWS 821 "))
				check_reference(rows[6:11], rows[11], (26, 18, 0), "dev-12")
			else:
				check(b.turns == [True] and not any(b.counts[1]))
	print("PASS last switch settled at the eighth sample, ninth sample refused, no additional upward edge", flush=True)


def replay(raw, names):
	# The measured counts and final contact order come from the physical
	# DEV-11 run. Only the exact instant of the input change is modeled.
	old, _, symbols = images(True, revision=11)
	distance = [4224, 6327, 3458]
	late(old, symbols, 2, distance, previous=True)
	late(raw, names, 2, distance)


def verify(raw, slots, names):
	with patch.object(full, "FullHomeBoard", ContactBoard), patch.object(full, "IDENTITY", IDENTITY), \
			patch.object(full, "FULL_HOME", CONTACT):
		full.verify(raw, slots, names, release="dev-12")
	# Process all three late contacts on different ticks, then on one
	# tick. A partial mask must preserve the pulses for the other towers.
	late(raw, names, 7, [44, 80, 55])
	late(raw, names, 7, [32]*3)
	paired_contacts(raw, names)
	settling(raw, names)


if __name__ == "__main__":
	check(len(sys.argv) == 1)
	raw, slots, names = images(True, revision=12)
	verify(raw, slots, names)
	replay(raw, names)
