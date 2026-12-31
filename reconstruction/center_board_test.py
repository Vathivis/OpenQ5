# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Check the DEV-15 center contact and return on the linked ARM program."""
from struct import pack_into, unpack
from unittest.mock import patch

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1

from diagnostic_f103 import check
from diagnostic_gpio import A, B, E, ENABLES, HEATERS, STEPS
from firmware_f103 import CENTER, images
import reference_test as ref
from two_pass_test import Prehome
import usb_f103 as usb

IDENTITY = "FIRMWARE_NAME:OpenQ5 F103 DEV-15"
TOP, CONTACT, FLOOR = 16682, 1480, 1440
TRAVEL = TOP-CONTACT
FIRST = (56, 48, 30)
REFERENCE = [list(FIRST), [160]*3, [160]*3, [186, 178, 160], [640]*3]
PULSES = ((E+16, 9), (B+16, 32), (E+16, 9 << 16), (B+16, 32 << 16))


class CenterGuard(ref.TowerGuard):
	def write(self, addr, value):
		b = self.board
		if not b.center or not b.window or addr not in (E+16, B+16):
			return super().write(addr, value)
		check(b.watch == ref.WATCHDOG and b.authorized and b.cleared and not b.reset_pending)
		check(all(map(self.held, HEATERS+ENABLES[3:]+STEPS[3:])))
		check(all(self.held((p, n, 0)) for p, n, _ in ENABLES[:3]))
		if (addr, value) in ((E+16, 4), (B+16, 528)):
			check(not b.high and all(map(self.held, STEPS)))
			check(b.stationary[-3:] == [True]*3 and not b.up)
			check(len(b.reverse) < 2 and addr == (E+16, B+16)[len(b.reverse)])
			b.reverse.append(addr)
			return
		check(len(b.reverse) in (0, 2))
		up = bool(b.reverse)
		check(self.held((E, 2, up)) and self.held((B, 9, up)) and self.held((B, 4, up)))
		index = len(b.edges)%4
		check((addr, value) == PULSES[index], b.case, addr, value)
		b.edges.append((addr, value))
		if index == 0:
			check(not b.high and b.heard and not b.broken and not b.contacts & 7)
			check(b.clock-b.heard < 150000 and b.clock-b.ping <= 200000)
			check(up or not (b.contacts & 8 or b.closed_seen), "Downward edge after probe contact")
			check(not b.groups or b.clock > b.groups[-1][1])
			b.groups.append([6 if up else 5, b.clock, 7, len(b.sensors.samples)])
			b.high = 3
			if up:
				b.up += 1
			else:
				b.down += 1
			for i in range(3):
				b.distance[i] += -1 if up else 1
		elif index == 1:
			check(b.high == 3 and b.clock == b.groups[-1][1])
			b.high = 7
		else:
			check(b.high == (7 if index == 2 else 4))
			b.high = 4 if index == 2 else 0


class Center(Prehome):
	release_id = "dev-15"
	output = CENTER
	tests = {"LOWER": "CENTER"}

	def __init__(self, *args, **kwargs):
		super().__init__(*args, **kwargs)
		self.guard = CenterGuard(self)
		self.case = "nominal"
		self.center = self.down = self.up = self.skipped = self.seed = 0
		self.probe_at = TRAVEL
		self.closed_seen = self.late_edge = False
		self.released_at = None
		self.reverse, self.stationary = [], []

	def observe(self, slot):
		super().observe(slot)
		_, symbols = usb.unpack_slot((self.output/(slot+".elf")).read_bytes(), slot)
		for symbol, hook in (("q5_center_start", self.begin_center),
				("q5_center_poll", self.seed_position), ("q5_center_tick", self.sample_center)):
			pc = symbols[symbol] & ~1
			self.u.hook_add(UC_HOOK_CODE, hook, begin=pc, end=pc)

	def begin_center(self, u, pc, width, context):
		check(self.window and not self.center and not self.high and not self.contacts)
		check(len(self.enabled) == 2 and not self.heat and self.counts == REFERENCE, self.counts)
		check(self.line == (0, 0, 17322, 0, 0, TOP, 150, 300) and self.turns == [True, False, True, False])
		check(unpack("<3i", u.mem_read(u.reg_read(UC_ARM_REG_R1), 12)) == (0, 0, TOP))
		self.center = u.reg_read(UC_ARM_REG_R0)

	def seed_position(self, u, pc, width, context):
		if not self.seed:
			return
		# Only the bounded fault fixtures skip the long open-input descent.
		# Q5Center.down is the fourth uint32_t. Leave all guards, input
		# history, command count and the watchdog progress unchanged.
		check(self.center and not self.skipped and not self.down and not self.up and not self.contacts)
		check(u.reg_read(UC_ARM_REG_R0) == self.center and not u.reg_read(UC_ARM_REG_R1))
		check(unpack("<9I", u.mem_read(self.center, 36)) == (1, 1, 1, 0, 0, 0, 0, 0, 0))
		self.put(self.center+12, self.seed, 4)
		self.skipped, self.seed = self.seed, 0

	def sample_center(self, u, pc, width, context):
		check(self.center and u.reg_read(UC_ARM_REG_R0) == self.center and not self.high)
		if self.closed_seen and not self.reverse:
			self.stationary.append(bool(u.reg_read(UC_ARM_REG_R1) & 8))
		if self.case in ("early pulse", "bounce") and not self.late_edge and self.down+self.skipped == self.probe_at:
			# The scheduled tick already read PA11 open. Its final
			# pre-pulse input read must see the newly closed probe.
			check(not u.reg_read(UC_ARM_REG_R1) and not self.closed_seen)
			self.late_edge = True

	def read(self, u, access, addr, width, value, context):
		if self.window and self.center and addr == A+8:
			if self.reverse:
				active = self.case == "stuck" or self.up < 4 or (self.case == "recontact" and self.up >= 8)
				if not active and self.released_at is None:
					self.released_at = self.up
			elif self.case == "bounce":
				active = self.late_edge and not len(self.stationary)%2
			elif self.case == "early pulse":
				active = self.late_edge
			else:
				active = self.probe_at is not None and self.down+self.skipped >= self.probe_at
			self.contacts = (self.contacts & ~8) | (8 if active else 0)
			self.closed_seen |= active
			if self.case == "tower" and self.down >= 3:
				self.contacts |= 4
		super().read(u, access, addr, width, value, context)

	def time_step(self):
		super().time_step()
		if self.case == "cancel UART" and self.center and self.down == 3 and not self.broken:
			self.broken = True
			self.rx.extend((byte, 0) for byte in b"M112\n")
		if self.case == "sensor rail" and self.center and self.down == 3:
			self.sensors.inputs[11] = 4095

	def sample_probe(self, *masks):
		for mask in masks:
			self.contacts = mask
			self.tick_us()
		return self.command("SWITCHES?")[-2]


def fixture(raw, names, slot="A"):
	# A nonempty fixture label suppresses the inherited PNG output.
	with patch.object(ref.board, "IDENTITY", IDENTITY):
		b = Center(raw, names, "LOWER", "center test").boot(slot)
	b.put(ref.RCC+0x24, 1 << 29, 4)
	ref.board.profile(b, b"grid=13\nrim=89\n", jobs=0)
	b.observe(slot)
	return b


def preflight(raw, names):
	for history, raw_mask, reason in (
			((), 0, "CHECK PROBE"), ((8, 0), 0, "CHECK PROBE"),
			((8, 8), 0, "CHECK PROBE"), ((8, 8), 8, "SWITCH OR PROBE")):
		b = fixture(raw, names)
		if history:
			counts = b.sample_probe(*history)
			check(counts == ("PROBE OPEN HITS 0  RELEASES 0" if len(history) == 2 and history[-1] == 0
				else "PROBE ACTIVE HITS 1  RELEASES 0"), counts)
		b.contacts = raw_mask
		blocked(b, reason)
	for fmt, offset, number in (("<h", 893, 27), ("<f", 153, 218.528), ("<f", 800, 0.1),
			("<f", 808, 18.4), ("<f", 0x400, 0.1)):
		b = fixture(raw, names)
		check(b.sample_probe(8, 8, 0, 0) == "PROBE OPEN HITS 1  RELEASES 1")
		e = b.bus.bytes
		pack_into(fmt, e, offset, number)
		e[104] = 0
		e[104] = sum(e[:1100]) & 255
		blocked(b, "CENTER PROFILE")
	print("PASS CENTER refused without a complete probe test, with PA11 held, and for five saved profile changes", flush=True)


def blocked(b, reason):
	rows = b.send()
	check(rows[-1] == "Error:Bench blocked "+reason, rows)
	check(not b.center and not b.watch and not b.directions and not b.enabled and not b.edges and not b.heat)
	b.guard.check_idle()


def inherited_reference(raw, names):
	b = fixture(raw, names)
	blocked(b, "CHECK PROBE")
	b.tests = {"LOWER": "REFERENCE"}
	ref.checked(b, full=True)
	check(b.counts == REFERENCE and not b.center and not b.reverse and not b.contacts)
	check(b.turns == [True, False, True, False] and b.distance == [826, 818, 800])
	print("PASS DEV-15 REFERENCE runs without a probe test and stops after the 640-step travel", flush=True)


def run_center(b, reason, down, up, z):
	check(b.sample_probe(8, 8, 0, 0) == "PROBE OPEN HITS 1  RELEASES 1")
	prior = bytes(b.bus.bytes)
	rows = b.send(budget=1500000000)
	status = "DONE" if reason == "OK" else "ABORT"
	check(rows[:3] == ["CHECKING LOCKED", "SAMPLING LOCKED", "WAIT PANEL"] and rows[5] == "START", rows)
	check(rows[6:11] == [f"{phase} X:{x} Y:{y} Z:{z}" for phase, (x, y, z) in zip(b.phases, REFERENCE)], rows)
	check((b.down, b.up) == (down, up) and b.counts == REFERENCE, b.case, b.down, b.up, rows)
	check(rows[11] == f"CENTER DOWN:{down+b.skipped} UP:{up} Z:{z}", rows)
	check(rows[-2].startswith("WINDOWS ") and rows[-2].endswith(" GUARD "+reason), rows)
	check(rows[-1] == f"{status} GROUPS {len(b.groups)} LOCKED RESET", rows)
	check(b.watch == ref.WATCHDOG and b.reset_pending and b.cleared and not b.window and not b.high)
	check(not b.heat and not b.erase and not b.program and bytes(b.bus.bytes) == prior)
	check(len(b.edges) == 4*len(b.groups) and len(b.refresh) == len(b.groups)//32)
	check(b.dry_end-b.dry_start == 5120 and b.clock-b.refresh[-1] < 960000)
	if reason == "OK":
		windows = len(b.groups)+19
		conversions = len(b.sensors.samples)-b.active_start
		check(rows[-2].startswith(f"WINDOWS {windows} SINGLE ") and conversions == 32*windows,
			rows[-2], windows, conversions)
	for (phase, start, _, prior), (after, end, _, current) in zip(b.groups, b.groups[1:]):
		check(current-prior >= 32)
		if phase == after and phase >= 5:
			check(5000 <= end-start <= 7000, b.case, phase, start, end)
	check(b.clock-b.start_time < 210000000)
	# Resume the final ARM loop with a command waiting. The completed
	# operation must remain locked until the modeled watchdog resets it.
	count, output = len(b.events), bytes(b.tx)
	b.rx.extend((byte, 0) for byte in b"BENCH CENTER\n")
	pending = len(b.rx)
	b.u.emu_start(b.u.reg_read(UC_ARM_REG_PC) | 1, 0, count=1024)
	# Unicorn can replay the last UART newline when it resumes the
	# store that stopped emulation. No command byte may be read.
	check(len(b.events) == count and bytes(b.tx).rstrip(b"\n") == output.rstrip(b"\n") and len(b.rx) == pending,
		b.events[count:], bytes(b.tx)[len(output):], pending, len(b.rx))
	b.guard.check_idle()
	print("PASS CENTER", b.case, "GUARD", reason, "groups down/up", down, up,
		"skipped open groups", b.skipped, "watchdog refreshes", len(b.refresh), "us", b.clock-b.start_time, flush=True)


def nominal(raw, names):
	b = fixture(raw, names)
	for command in ("BENCH CENTER 1", "BENCH CENTER X", "G28", "G1 Z10", "M104 S100", "BENCH DESCEND"):
		b.expect(command, "Error:Command disabled")
	run_center(b, "OK", TRAVEL, TRAVEL, CONTACT)
	check(b.stationary == [True]*3 and b.released_at == 4 and not b.contacts)
	check(b.distance == [826, 818, 800])
	check(b.groups[-2*TRAVEL][0] == 5 and b.groups[-TRAVEL][0] == 6)
	check(b.clock-b.start_time > 9*(1 << 24))


def faults(raw, slots, names):
	for case, reason, contact, seed, down, up, z in (
			("early", "CENTER EARLY", 4, 0, 4, 0, 0),
			("early pulse", "CENTER EARLY", 3, 0, 3, 0, 0),
			("missing", "CENTER MISS", None, TOP-FLOOR-2, 2, 0, 0),
			("bounce", "CENTER BOUNCE", TRAVEL, TRAVEL-2, 2, 0, 0),
			("stuck", "CENTER STUCK", TRAVEL, TRAVEL-2, 2, 160, CONTACT),
			("recontact", "CENTER RECONTACT", TRAVEL, TRAVEL-2, 2, 8, CONTACT),
			("tower", "CENTER SWITCH", TRAVEL, 0, 3, 0, 0),
			("sensor rail", "ADC RAIL", TRAVEL, 0, 3, 0, 0),
			("cancel UART", "LINK", TRAVEL, 0, 3, 0, 0)):
		b = fixture(ref.slot_b(raw, slots["B"]), names, "B") if case == "early pulse" else fixture(raw, names)
		b.case, b.probe_at, b.seed = case, contact, seed
		run_center(b, reason, down, up, z)
		if case == "early pulse":
			check(b.late_edge and b.closed_seen and not b.stationary)
		if case == "bounce":
			check(b.late_edge and b.stationary == [True, False]*4+[True])
		if case in ("stuck", "recontact"):
			check(b.released_at == (4 if case == "recontact" else None))


def verify(raw, slots, names):
	preflight(raw, names)
	inherited_reference(raw, names)
	faults(raw, slots, names)
	nominal(raw, names)


if __name__ == "__main__":
	verify(*images(True, revision=15))
