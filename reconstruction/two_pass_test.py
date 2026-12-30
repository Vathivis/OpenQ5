# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Follow the GPIO edges and the Cartesian handoff in both DEV-13 and DEV-14 ARM slots."""
from struct import pack_into, unpack
import sys
from unittest.mock import patch

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R2, UC_ARM_REG_R3

from bench_client import Session, UpdateError, check_reference
from contact_test import LateContact
from diagnostic_f103 import check
from firmware_f103 import PREHOME, TWO_PASS, images
import reference_test as ref
import usb_f103 as usb

IDENTITY = "FIRMWARE_NAME:OpenQ5 F103 DEV-13"
TRIMS = (26, 18, 0)
HEIGHT = 218529*80//1000


class TwoPassBoard(ref.ReferenceBoard):
	identity = IDENTITY
	output = TWO_PASS

	def boot(self, name="A"):
		with patch.object(ref, "IDENTITY", self.identity), patch.object(ref, "REFERENCE", self.output):
			return super().boot(name)


class PrehomeBoard(TwoPassBoard):
	identity = "FIRMWARE_NAME:OpenQ5 F103 DEV-14"
	output = PREHOME


class TwoPass(LateContact):
	release_id = "dev-13"
	phases = ref.PHASES+("TRAVEL",)
	output = TWO_PASS
	line = None

	def observe(self, slot):
		# The direction pins stay low from ALIGN into TRAVEL. Use the
		# actual planner call to split the two sets of downward edges.
		_, syms = usb.unpack_slot((self.output/(slot+".elf")).read_bytes(), slot)
		begin = syms["q5_path_begin"] & ~1

		def start(u, pc, width, context):
			if not self.window:
				return
			check(self.line is None and self.stage == 3 and not self.high and not self.contacts)
			check(len(self.enabled) == 2 and not self.heat and not u.reg_read(UC_ARM_REG_R2))
			self.line = unpack("<6i2I", u.mem_read(u.reg_read(UC_ARM_REG_R3), 32))
			self.started = self.clock

		self.u.hook_add(UC_HOOK_CODE, start, begin=begin, end=begin)

	def pulse_stage(self):
		return 4 if self.line else self.stage

	def switches(self):
		super().switches()
		if self.fault == "repeat limits" and self.stage == 2:
			# Model X closing 20 steps sooner and Y 20 steps later.
			if self.distance[0] <= 20:
				self.contacts |= 1
			if self.distance[1] > -20:
				self.contacts &= ~2
		if self.line and self.counts[4][2] == 639:
			if self.fault == "travel probe":
				self.contacts |= 8
			if self.fault == "travel switch":
				self.contacts |= 4


class Prehome(TwoPass):
	release_id = "dev-14"
	output = PREHOME


def finish(b, distance, *, trims=TRIMS, repeat=(160, 160, 160), height=HEIGHT, extra=0):
	b.distance = distance.copy()
	rows = ref.checked(b, full=True)
	align = [160+t for t in trims]
	counts = [distance, [160]*3, list(repeat), align, [640]*3]
	check(b.counts == counts and b.turns == [True, False, True, False], rows)
	check(b.distance == [160-repeat[i]+align[i]+640 for i in range(3)] and not b.contacts)
	# This check is independent of the C code and the serial phase counts.
	check(b.line == (0, 0, height-160, 0, 0, height-800, 150, 300), b.line)
	expected = [(phase, sum(1 << i for i in range(3) if n < pulses[i]))
		for phase, pulses in enumerate(counts) for n in range(max(pulses))]
	check([(phase, mask) for phase, _, mask, _ in b.groups] == expected)
	previous = b.started
	for i, (_, clock, _, _) in enumerate(b.groups[-640:]):
		# Start and finish at rest. The first and last 0.5 mm take
		# twice as long as a segment at the requested 150 mm/min.
		period = 10000 if i < 40 or i >= 600 else 5000
		check(period <= clock-previous <= period+2000, i, clock-previous)
		previous = clock
	n = len(expected)
	check(len(b.refresh) == n//32 and b.clock-b.refresh[-1] < 960000)
	check(len(b.sensors.samples)-b.active_start == 32*(n+15+extra))
	check_reference(rows[6:-1], rows[-1], trims, b.release_id, limit=height+160)
	print("PASS seek", distance, "repeat", repeat, "align", align, "line", b.line[:6],
		"groups", n, "us", b.clock-b.start_time, flush=True)


def profiles(raw, names):
	# Send the real settings report through the PC parser. A fractional
	# lift must reduce the limit even when it is less than one step.
	for length, lift, limit in ((218.529, 0, 17642), (218.529, 0.011, 17641), (218.529, 1.26, 17541),
			(230, 0.010, 18559), (10, 0.001, None)):
		b = ref.fixture(raw, names)
		e = b.bus.bytes
		pack_into("<f", e, 153, length)
		pack_into("<f", e, 0x400, lift)
		e[104] = 0
		e[104] = sum(e[:1100]) & 255
		session = Session(ref.Cable(b).client(), release=b.release_id, report=lambda *args: None)
		try:
			trims = session.reference_profile()
			check(limit and session.seek_limit == limit and trims == TRIMS)
		except UpdateError as error:
			check(limit is None and session.seek_limit is None and "height too small" in str(error))
		try:
			session.idle()
			check(limit is not None)
		except UpdateError as error:
			check(limit is None and "REFERENCE PROFILE" in str(error))
		check(not b.watch and not b.edges and not b.enabled and not b.heat)
	print("PASS five linked settings reports and first approach limits, no output enabled", flush=True)


def success(raw, slots, names):
	b = ref.fixture(raw, names, timer=True)
	check(b.send() == ["CHECKING LOCKED", "DONE TIMER 0 LOCKED RESET"])
	check(b.watch == ref.WATCHDOG and not b.refresh and not b.edges and not b.enabled and not b.heat)
	b = ref.fixture(raw, names)
	for command in ("G28", "G1 Z10", "M104 S100", "BENCH DESCEND", "BENCH REFERENCE 1", "BENCH BED"):
		b.expect(command, "Error:Command disabled")
	b.observe("A")
	b.inject(b.output, "A", 2)
	finish(b, [302, 917, 87])
	check(b.injected == 2)
	with patch.object(ref.board, "IDENTITY", ref.IDENTITY):
		b = ref.Reference(ref.slot_b(raw, slots["B"]), names, "LOWER", "noise").boot("B")
	b.put(ref.RCC+0x24, 1 << 29, 4)
	ref.board.profile(b, b"grid=13\nrim=89\n", jobs=0)
	b.sensors.inputs.update({10: 3944, 11: 3936})
	b.dry_clock = 12000000
	b.observe("B")
	# Distinct first counts make reuse of the first pass on a late
	# second contact visible. Only the repeated contact can set the datum.
	b.inject(b.output, "B", 5, stage=2)
	finish(b, [17, 47, 76])
	check(b.injected == 5)
	b = ref.fixture(raw, names, "repeat limits")
	b.observe("A")
	e = b.bus.bytes
	trims = (0, 40, 9)
	pack_into("<3h", e, 893, *trims)
	pack_into("<f", e, 0x400, 1.26)
	e[104] = 0
	e[104] = sum(e[:1100]) & 255
	finish(b, [41, 101, 51], trims=trims, repeat=(140, 180, 160), height=HEIGHT-101)
	b = ref.fixture(raw, names)
	b.observe("A")
	b.inject(b.output, "A", 7, stage=2, bounce=4)
	finish(b, [37, 17, 36], extra=5)


def stops(raw, names):
	for fault, reason, phase, counts in (
			("stuck", "NO RELEASE", 1, [160]*3), ("lost contact", "LOST CONTACT", 0, [38, 38, 30]),
			("recontact", "RECONTACT", 1, [12]*3), ("bounce", "UNSTABLE", 0, [37, 37, 30]),
			("early", "REPEAT ERROR", 2, [139, 141, 141]), ("late repeat", "NO CONTACT", 2, [180, 160, 160]),
			("last probe", "PROBE", 3, [185, 178, 160]), ("repeat bounce", "UNSTABLE", 2, [160]*3),
			("travel switch", "RECONTACT", 4, [639]*3), ("travel probe", "PROBE", 4, [639]*3)):
		b = ref.fixture(raw, names, fault)
		b.observe("A")
		if fault == "repeat bounce":
			b.inject(b.output, "A", 7, stage=2, bounce=5)
		ref.checked(b, reason, full=True)
		check(b.pulse_stage() == phase and b.counts[phase] == counts, fault, b.counts)
		check(bool(b.line) == (phase == 4) and not any(map(any, b.counts[phase+1:])))
	print("PASS contact, release, repeat and alignment faults, stop at 639 of 640 path steps", flush=True)


def travel(raw, names, missing=False, *, board=TwoPassBoard, motion=TwoPass):
	# A 230 mm vertical length gives the longest accepted approach.
	# Also test a missing switch with a fractional lift. It must stop
	# at the adjusted pulse limit, before starting the release.
	with patch.object(ref, "IDENTITY", board.identity), patch.object(ref, "Reference", motion):
		b = ref.fixture(raw, names)
		b.observe("A")
		e = b.bus.bytes
		pack_into("<f", e, 153, 230.0)
		if missing:
			pack_into("<f", e, 0x400, 0.010)
		e[104] = 0
		e[104] = sum(e[:1100]) & 255
		if missing:
			b.distance = [18400, 18500, 18560]
			ref.checked(b, "NO CONTACT", full=True)
			check(b.counts == [[18400, 18500, 18559]]+[[0]*3]*4 and b.line is None)
			print("PASS missing third switch with lift, stopped after", len(b.groups), "groups", flush=True)
		else:
			finish(b, [18100, 18560, 18490], height=18400)
		check(b.clock-b.start_time > 5*(1 << 24))


def motion_cases(raw, slots, names):
	success(raw, slots, names)
	stops(raw, names)
	ref.blocked(raw, names, panel_errors=True)
	ref.active_stops(raw, names)


def verify(raw, slots, names):
	with patch.object(ref, "IDENTITY", IDENTITY), patch.object(ref, "Reference", TwoPass):
		ref.host_checks(raw, names, "dev-13")
		profiles(raw, names)
		motion_cases(raw, slots, names)


def verify_prehome(raw, slots, names):
	with patch.object(ref, "IDENTITY", PrehomeBoard.identity), patch.object(ref, "Reference", Prehome):
		ref.host_checks(raw, names, Prehome.release_id)
		profiles(raw, names)
		motion_cases(raw, slots, names)


if __name__ == "__main__":
	check(len(sys.argv) == 1)
	raw, slots, names = images(True, revision=13)
	verify(raw, slots, names)
	travel(raw, names)
	travel(raw, names, missing=True)
