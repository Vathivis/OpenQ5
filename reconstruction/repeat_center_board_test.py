# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Check both DEV-17 center contacts with GPIO-derived probe feedback."""
from struct import unpack
from unittest.mock import patch

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1

from center_board_test import Center, PULSES, REFERENCE, TOP, blocked
from diagnostic_f103 import check
from diagnostic_gpio import A, B, E, ENABLES, HEATERS, STEPS
from firmware_bench_test import COUNTER
from firmware_f103 import GRID_TEN, images
import reference_test as ref
from two_pass_test import Prehome
import usb_f103 as usb

IDENTITY = "FIRMWARE_NAME:OpenQ5 F103 DEV-17"
FIRST, SECOND = 1547, 1546
BACKOFF = 160
STROKES = (TOP-FIRST, BACKOFF, FIRST+BACKOFF-SECOND, TOP-SECOND)
PERIODS = (4000, 4000, 12000, 4000)
REFERENCE_CLOCK_STEP, CENTER_CLOCK_STEP = 200, 80
DIR_PINS = ((E, 2), (B, 9), (B, 4))


class RepeatGuard(ref.TowerGuard):
	def write(self, addr, value):
		b = self.board
		if not b.center or not b.window or addr not in (E+16, B+16):
			return super().write(addr, value)
		check(b.watch == ref.WATCHDOG and b.authorized and b.cleared and not b.reset_pending)
		check(all(map(self.held, HEATERS+ENABLES[3:]+STEPS[3:])))
		check(all(self.held((port, pin, 0)) for port, pin, _ in ENABLES[:3]))
		direction = 4 if addr == E+16 else 528
		if value in (direction, direction << 16):
			self.turn(addr, value == direction)
			return
		up = b.stroke % 2 == 1
		check(not b.half_turn and all(self.held((port, pin, up)) for port, pin in DIR_PINS))
		index = len(b.edges) % 4
		check((addr, value) == PULSES[index], b.case, addr, value)
		b.edges.append((addr, value))
		if index == 0:
			check(not b.high and b.heard and not b.broken and not b.contacts & 7)
			check(b.clock-b.heard < 150000 and b.clock-b.ping <= 200000)
			check(up or not (b.contacts & 8 or b.closed[b.stroke//2]), "Downward edge after probe contact")
			check(not b.groups or b.clock > b.groups[-1][1])
			b.groups.append([5+b.stroke, b.clock, 7, len(b.sensors.samples)])
			b.high = 3
			b.stroke_groups[b.stroke] += 1
			b.height += 1 if up else -1
			for i in range(3):
				b.distance[i] += -1 if up else 1
		elif index == 1:
			check(b.high == 3 and b.clock == b.groups[-1][1])
			b.high = 7
		else:
			check(b.high == (7 if index == 2 else 4))
			b.high = 4 if index == 2 else 0

	def turn(self, addr, up):
		b = self.board
		check(not b.high and all(map(self.held, STEPS)))
		check(b.stroke < 3 and up == (b.stroke % 2 == 0))
		if not b.half_turn:
			check(addr == E+16)
			if up:
				check(b.closed_ticks[b.stroke//2] == [True]*3)
			else:
				check(b.open_ticks[0] >= 3 and not b.contacts, b.open_ticks, b.contacts)
			check(b.stroke_groups[b.stroke]+(b.skipped if not b.stroke else 0) == STROKES[b.stroke])
			b.half_turn = True
		else:
			check(addr == B+16)
			b.half_turn = False
			b.stroke += 1


class RepeatCenter(Prehome):
	release_id = "dev-17"
	output = GRID_TEN
	tests = {"LOWER": "CENTER"}
	sample_probe = Center.sample_probe

	def __init__(self, *args, **kwargs):
		super().__init__(*args, **kwargs)
		self.guard = RepeatGuard(self)
		self.case = "nominal"
		self.center = self.stroke = 0
		self.height = TOP
		self.half_turn = False
		self.stroke_groups = [0]*4
		self.skipped = 0
		self.closed = [False, False]
		self.closed_ticks = [[], []]
		self.open_ticks = [0, 0]
		self.tick_at = self.tick_samples = self.reference_return = self.interval_anchor = 0
		self.idle_due = self.jump_at = self.idle_advances = 0
		self.delayed_step = False

	def observe(self, slot):
		super().observe(slot)
		_, symbols = usb.unpack_slot((self.output/(slot+".elf")).read_bytes(), slot)
		for symbol, hook in (("q5_center_start", self.begin_center),
				("q5_center_poll", self.poll_center), ("q5_center_tick", self.sample_center),
				("q5_reference_tick", self.reference_tick)):
			pc = symbols[symbol] & ~1
			self.u.hook_add(UC_HOOK_CODE, hook, begin=pc, end=pc)

	def begin_center(self, u, pc, width, context):
		Center.begin_center(self, u, pc, width, context)

	def reference_tick(self, u, pc, width, context):
		self.reference_return = u.reg_read(UC_ARM_REG_LR) & ~1

	def poll_center(self, u, pc, width, context):
		self.seed_position(u, pc, width, context)
		# Advance only an idle wait after the next full cold window. Run
		# every active ADC, GPIO, UART and deadline check in the ARM image.
		if (self.interval_anchor and self.tick_at and self.jump_at != self.tick_at and
				len(self.sensors.samples)-self.tick_samples >= 32):
			self.idle_due = self.interval_anchor + PERIODS[self.stroke]
			self.jump_at = self.tick_at

	def seed_position(self, u, pc, width, context):
		if self.case not in ("early repeat", "missing repeat") or self.skipped:
			return
		# Only the bounded slot B fault tests skip the open fast descent.
		check(self.center and not any(self.stroke_groups) and not self.contacts)
		check(u.reg_read(UC_ARM_REG_R0) == self.center and not u.reg_read(UC_ARM_REG_R1))
		check(unpack("<9I", u.mem_read(self.center, 36)) == (1, 1, 1, 0, 0, 0, 0, 0, 0))
		self.skipped = STROKES[0]-4
		self.put(self.center+12, self.skipped, 4)
		self.height -= self.skipped
		self.distance = [position+self.skipped for position in self.distance]

	def sample_center(self, u, pc, width, context):
		check(self.center and u.reg_read(UC_ARM_REG_R0) == self.center and not self.high)
		self.tick_at, self.tick_samples = self.clock, len(self.sensors.samples)
		contact = bool(u.reg_read(UC_ARM_REG_R1) & 8)
		if self.case == "late deadline" and self.stroke_groups[0] == 3 and not self.delayed_step:
			check(not contact)
			self.delayed_step = True
			self.clock += 1200
		pass_index = self.stroke // 2
		if self.stroke % 2:
			self.open_ticks[pass_index] = 0 if contact else self.open_ticks[pass_index]+1
		elif self.closed[pass_index]:
			self.closed_ticks[pass_index].append(contact)

	def read(self, u, access, addr, width, value, context):
		if self.window and self.center and addr == A+8:
			pass_index = self.stroke // 2
			threshold = SECOND if pass_index else FIRST
			if self.stroke % 2:
				threshold += 3
			contact = self.height <= threshold
			if self.case == "early" and self.stroke == 0 and self.stroke_groups[0] >= 3:
				contact = True
			if self.stroke == 2 and self.case in ("early repeat", "missing repeat"):
				contact = self.case == "early repeat" and self.height <= FIRST+21
			self.contacts = (self.contacts & ~8) | (8 if contact else 0)
			if not self.stroke % 2:
				self.closed[pass_index] |= contact
			if self.case == "tower" and self.stroke_groups[0] >= 3:
				self.contacts |= 4
		super().read(u, access, addr, width, value, context)
		if addr == COUNTER and self.center and self.reference_return:
			if self.reference_return <= u.reg_read(UC_ARM_REG_PC) < self.reference_return+24:
				self.interval_anchor = self.clock
				self.reference_return = 0

	def time_step(self):
		if self.center and self.window:
			if self.idle_due-self.clock > CENTER_CLOCK_STEP:
				self.clock = self.idle_due-CENTER_CLOCK_STEP
				self.idle_advances += 1
			self.idle_due = 0
			# The reference fixture charges 200 us even for consecutive
			# timer reads. Keep the 1 ms firmware deadline and use a
			# smaller charge for the faster center cadence.
			self.clock += CENTER_CLOCK_STEP-REFERENCE_CLOCK_STEP
		super().time_step()
		if self.center and self.stroke_groups[0] == 3:
			if self.case == "ADC rail":
				self.sensors.inputs[11] = 4095
			if self.case == "UART cancel" and not self.broken:
				self.broken = True
				self.rx.extend((byte, 0) for byte in b"M112\n")


def fixture(raw, names, slot="A"):
	with patch.object(ref.board, "IDENTITY", IDENTITY):
		b = RepeatCenter(raw, names, "LOWER", "repeat center test").boot(slot)
	b.put(ref.RCC+0x24, 1 << 29, 4)
	ref.board.profile(b, b"grid=13\nrim=89\n", jobs=0)
	b.observe(slot)
	return b


def check_stopped(b):
	count, output = len(b.events), bytes(b.tx)
	b.rx.extend((byte, 0) for byte in b"BENCH CENTER\n")
	pending = len(b.rx)
	b.u.emu_start(b.u.reg_read(UC_ARM_REG_PC) | 1, 0, count=1024)
	check(len(b.events) == count and bytes(b.tx).rstrip(b"\n") == output.rstrip(b"\n") and len(b.rx) == pending)
	b.guard.check_idle()


def run_center(b, reason):
	check(b.sample_probe(8, 8, 0, 0) == "PROBE OPEN HITS 1  RELEASES 1")
	prior = bytes(b.bus.bytes)
	rows = b.send(budget=1500000000)
	status = "DONE" if reason == "OK" else "ABORT"
	check(rows[:3] == ["CHECKING LOCKED", "SAMPLING LOCKED", "WAIT PANEL"] and rows[5] == "START", rows)
	check(rows[6:11] == [f"{phase} X:{x} Y:{y} Z:{z}" for phase, (x, y, z) in zip(b.phases, REFERENCE)], rows)
	check(b.counts == REFERENCE and rows[-2].endswith(" GUARD "+reason), rows)
	check(rows[-1] == f"{status} GROUPS {len(b.groups)} LOCKED RESET", rows)
	check(b.watch == ref.WATCHDOG and b.reset_pending and b.cleared and not b.window and not b.high)
	check(not b.heat and not b.erase and not b.program and bytes(b.bus.bytes) == prior)
	check(len(b.edges) == 4*len(b.groups) and len(b.refresh) == len(b.groups)//32)
	check(b.dry_end-b.dry_start == 5120 and b.clock-b.refresh[-1] < 960000)
	for (phase, start, _, prior), (after, end, _, current) in zip(b.groups, b.groups[1:]):
		check(current-prior >= 32)
		if phase == after and phase >= 5:
			period = PERIODS[phase-5]
			check(period <= end-start <= period+2000, b.case, phase, start, end)
	check(b.clock-b.start_time < 200000000)
	check_stopped(b)
	return rows


def verify(raw, slots, names):
	b = fixture(raw, names)
	blocked(b, "CHECK PROBE")
	b = fixture(raw, names)
	for command in ("BENCH CENTER 1", "BENCH CENTER X", "G28", "G1 Z10", "M104 S100"):
		b.expect(command, "Error:Command disabled")
	nominal_rows = run_center(b, "OK")
	check(tuple(b.stroke_groups) == STROKES and b.height == TOP and b.distance == [826, 818, 800])
	check(b.closed_ticks == [[True]*3, [True]*3] and min(b.open_ticks) >= 3 and not b.contacts)
	check(len(nominal_rows) == 14 and nominal_rows[11] == f"CENTER DOWN:15296 UP:15296 FIRST:{FIRST} Z:{SECOND}", nominal_rows)
	fields = nominal_rows[-2].split()
	check(b.idle_advances and fields[0] == "WINDOWS" and int(fields[1])*32 == len(b.sensors.samples)-b.active_start,
		nominal_rows)
	print(f"PASS DEV-17 CENTER repeat GPIO strokes {STROKES}, stationary samples and heights {FIRST}, {SECOND}, "
		f"{b.clock-b.start_time} modeled us", flush=True)
	print("\n".join(nominal_rows), flush=True)

	for case, reason in (("early", "CENTER EARLY"), ("tower", "CENTER SWITCH"),
			("ADC rail", "ADC RAIL"), ("UART cancel", "LINK"), ("late deadline", "CENTER DEADLINE")):
		b = fixture(ref.slot_b(raw, slots["B"]), names, "B")
		b.case = case
		rows = run_center(b, reason)
		check(b.stroke_groups == [3, 0, 0, 0] and b.height == TOP-3)
		check(b.delayed_step == (case == "late deadline"))
		check(rows[11] == "CENTER DOWN:3 UP:0 FIRST:0 Z:0", rows)
	print("PASS DEV-17 slot B early contact, tower input, ADC rail, UART cancel and late deadline lock without a measurement", flush=True)

	for case, slow in (("early repeat", BACKOFF-21), ("missing repeat", BACKOFF+20)):
		b = fixture(ref.slot_b(raw, slots["B"]), names, "B")
		b.case = case
		rows = run_center(b, "CENTER REPEAT")
		check(b.stroke_groups == [4, BACKOFF, slow, 0] and b.height == FIRST+BACKOFF-slow)
		check(rows[11] == f"CENTER DOWN:{STROKES[0]+slow} UP:{BACKOFF} FIRST:{FIRST} Z:0", rows)
	print("PASS DEV-17 slot B rejects second contact outside the repeat window", flush=True)
	return nominal_rows


if __name__ == "__main__":
	verify(*images(revision=17))
