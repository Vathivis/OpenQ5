# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Exercise late repeat contacts and stop order on the DEV-13 ARM images."""
from unittest.mock import patch

from unicorn import UC_HOOK_CODE
from diagnostic_f103 import check
from diagnostic_gpio import A, B, C, D, E, RCC
from firmware_f103 import TWO_PASS, images
import reference_test as ref
from two_pass_test import TwoPass, IDENTITY, finish
from usb_f103 import unpack_slot

DISTANCE = [11, 23, 19]
REPEAT = [160, 160, 166]
ALIGN = [186, 178, 160]


class Boundary(TwoPass):
	boundary = failed_at = None

	def switches(self):
		super().switches()
		# The two ports see the same group. Wait for Z to finish it.
		if self.stage != 2:
			return
		if self.distance[2] > -6:
			self.contacts &= ~4
		if self.counts[2] == [8, 8, 8] and self.fault in ("repeat timeout", "repeat rail"):
			# Group 191 is the last before the next watchdog refresh.
			# Inject a fault on the bed conversion of the last pair.
			check(len(self.groups) == 191 and self.failed_at is None)
			self.failed_at = len(self.sensors.samples)+32
			if self.fault == "repeat timeout":
				self.sensors.failed = self.failed_at
			else:
				self.sensors.glitches[self.failed_at] = 4092

	def observe(self, slot):
		super().observe(slot)
		_, syms = unpack_slot((TWO_PASS/(slot+".elf")).read_bytes(), slot)
		begin = syms["q5_path_begin"] & ~1

		def boundary(u, pc, width, context):
			if not self.window:
				return
			check(not self.high and self.stage == 3 and not self.contacts)
			check(self.counts[2:] == [REPEAT, ALIGN, [0]*3], self.counts)
			self.boundary = len(self.groups)
			if self.fault == "serial handoff":
				self.broken = True
				self.rx.append((ord("M"), 0))
			elif self.fault == "contact handoff":
				self.contacts |= 1
			elif self.fault == "sensor handoff":
				self.sensors.glitches[len(self.sensors.samples)+32] = 4095
			elif self.fault == "timeout handoff":
				self.sensors.failed = len(self.sensors.samples)+31

		self.u.hook_add(UC_HOOK_CODE, boundary, begin=begin, end=begin)


def shutdown(b, refreshes):
	# Locate the final diag_inhibit. Check the actual GPIO writes in
	# addition to TowerGuard's checks of mode, latch and step polarity.
	start = max(i for i, event in enumerate(b.events) if event == (RCC+0x14, 20))
	writes = [(reg-16, mask) for reg, mask in b.events[start:] if reg-16 in (A, B, C, D, E)]
	check(writes[:4] == [(C, 8 << 16), (A, 65536 | 8), (E, 18), (B, 65536 | 256 | 8)], writes)
	check(writes[4:] == [(E, 9 << 16), (B, 32 << 16), (D, 64 << 16), (A, 64 << 16)], writes)
	check(len(b.refresh) == refreshes and not b.heat)
	b.guard.check_idle()


def late_cancel(raw, names):
	# A stop that arrives after the pre-tick UART check can be followed
	# by this group. No next group or watchdog refresh may follow it.
	with patch.object(ref.board, "IDENTITY", IDENTITY):
		b = Boundary(raw, names, "LOWER", "late cancel").boot()
	b.put(RCC+0x24, 1 << 29, 4)
	ref.board.profile(b, b"grid=13\nrim=89\n", jobs=0)
	b.distance = [56, 48, 47]
	_, syms = unpack_slot((TWO_PASS/"A.elf").read_bytes(), "A")
	tick = syms["q5_reference_tick"] & ~1
	sent = []

	def cancel(u, pc, width, context):
		if b.window and len(b.groups) == 31:
			check(not sent and not b.high and not b.contacts)
			sent.append(b.clock)
			b.rx.extend([(ord("."), 0), (ord("M"), 0), (ord("."), 0)])

	b.u.hook_add(UC_HOOK_CODE, cancel, begin=tick, end=tick)
	ref.checked(b, "LINK")
	check(sent and len(b.groups) == 32 and b.counts == [[32]*3]+[[0]*3]*4)
	shutdown(b, 0)
	print("PASS serial stop after pre-tick check, one group then disable without refresh", flush=True)


def verify(raw, slots, names):
	late_cancel(raw, names)
	cases = (("paired repeat", "OK"), ("serial handoff", "LINK"), ("contact handoff", "RECONTACT"),
		("sensor handoff", "ADC RAIL"), ("timeout handoff", "ADC TIMEOUT"),
		("repeat timeout", "ADC TIMEOUT"), ("repeat rail", "ADC RAIL"))
	for i, (fault, reason) in enumerate(cases):
		slot = "B" if i%2 else "A"
		image = raw if slot == "A" else ref.slot_b(raw, slots["B"])
		with patch.object(ref.board, "IDENTITY", IDENTITY):
			b = Boundary(image, names, "LOWER", fault).boot(slot)
		b.put(RCC+0x24, 1 << 29, 4)
		ref.board.profile(b, b"grid=13\nrim=89\n", jobs=0)
		b.observe(slot)
		# X and Y close between the tick sample and the pre-pulse poll.
		b.inject(TWO_PASS, slot, 3, stage=2)
		if reason == "OK":
			finish(b, DISTANCE, repeat=REPEAT)
		else:
			b.distance = DISTANCE.copy()
			ref.checked(b, reason, full=True)
			check(b.counts[4] == [0]*3 and b.broken == (fault == "serial handoff"))
		shutdown(b, len(b.groups)//32)
		if fault.startswith("repeat "):
			check(b.failed_at == len(b.sensors.samples) and b.sensors.samples[-32:] == [11, 10]*16)
			check(len(b.groups) == 191 and b.counts[2:] == [[8]*3, [0]*3, [0]*3])
			check(b.boundary is None and b.line is None and not b.injected)
		else:
			check(b.boundary == 535 and b.injected == 3)
			check([mask for stage, _, mask, _ in b.groups if stage == 2] == [7]*160+[4]*6)
			check(len(b.groups) == b.boundary+(640 if reason == "OK" else 0))
		print("PASS", slot, fault, reason, len(b.groups), "groups,", len(b.refresh), "refreshes", flush=True)


if __name__ == "__main__":
	verify(*images(True, revision=13))
