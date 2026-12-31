# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Run the DEV-16 and DEV-17 grids on linked ARM and modeled GPIO pins."""
from collections import deque
from struct import pack_into, unpack
from unittest.mock import patch

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2

from center_board_test import Center, REFERENCE, TOP
from diagnostic_f103 import check
from diagnostic_gpio import A, B, E, ENABLES, HEATERS, STEPS
from diagnostic_test import USART
from firmware_bench_test import COUNTER
from firmware_f103 import GRID_BOARD, GRID_TEN, images
from native_delta_test import Q5, geometry, project
from native_level_test import DOWN, RETURN, SETTLE, TRAVEL, UP
from native_survey_test import point
import reference_test as ref
from two_pass_test import Prehome
import usb_f103 as usb

IDENTITY = "FIRMWARE_NAME:OpenQ5 F103 DEV-16"
CLEARANCE = 1880
TRANSFER = TOP-CLEARANCE
HEIGHTS = [1460+(i*19)%63 for i in range(25)]
HEIGHTS_10 = [1450+(i*37)%101 for i in range(100)]
FIRST_HEIGHTS_10 = [max(1440, z+(i*11)%41-20) for i, z in enumerate(HEIGHTS_10)]
FIRST_HEIGHTS_10[:2] = [HEIGHTS_10[0]+20, HEIGHTS_10[1]-20]
XY_GROUPS = 84623
BACKOFF_STEPS = 160
APPROACH, XY, PROBE_DOWN, PROBE_UP, LIFT = range(5, 10)
GRID_PHASES = {TRAVEL: XY, RETURN: XY, DOWN: PROBE_DOWN, UP: PROBE_UP}
FIRST_SEEK, BACKOFF, REPEAT_SEEK, RETRACT = range(4)
ACTIVE_OUTPUTS = HEATERS+ENABLES[3:]+STEPS+tuple((port, pin, 0) for port, pin, _ in ENABLES[:3])
DIRECTIONS = ((E, 2), (B, 9), (B, 4))


class WriteCount:
	"""Retain the write count without storing each ADC or panel transaction."""
	def __init__(self, total):
		self.total = total

	def append(self, value):
		self.total += 1

	def __len__(self):
		return self.total


class GridGuard(ref.TowerGuard):
	def held_together(self, outputs):
		ports = {}
		for port, pin, high in outputs:
			if port not in ports:
				ports[port] = unpack("<4I", self.board.u.mem_read(port, 16))
			modes = ports[port][pin//8]
			latch = ports[port][3]
			check((modes >> (4*(pin%8))) & 15 == 2 and (latch >> pin) & 1 == high, port, pin, high)

	def write(self, addr, value):
		b = self.board
		if not b.grid or not b.window or addr not in (E+16, B+16):
			return super().write(addr, value)
		check(b.watch == ref.WATCHDOG and b.authorized and b.cleared and not b.reset_pending)
		if (addr == E+16 and value in (4, 4 << 16)) or (addr == B+16 and value & 0x02100210):
			self.direction(addr, value)
			return
		check(b.direction_e is None and len(b.enabled) == 2)
		index = len(b.edges)%4
		check(addr == (E+16, B+16, E+16, B+16)[index])
		pins = value if index < 2 else value >> 16
		limit = 9 if addr == E+16 else 32
		check(not pins & ~limit and value == (pins if index < 2 else pins << 16))
		if index == 0:
			check(not b.high and not b.contacts & 7 and not b.broken)
			check(b.heard and b.clock-b.heard < 150000 and b.clock-b.ping <= 200000)
			self.held_together(ACTIVE_OUTPUTS)
			b.rising_clock = b.clock
			b.high = ((pins >> 3) & 1) | ((pins & 1) << 1)
		elif index == 1:
			check(b.rising_clock == b.clock and (b.high or pins))
			b.high |= 4 if pins else 0
			b.group(b.high)
		else:
			check(b.edges[-2] == (addr, pins))
			check(b.get(addr-4) & limit == pins)
			b.high &= 4 if index == 2 else 0
		b.edges.append((addr, value))

	def direction(self, addr, value):
		b = self.board
		check(not b.high and not len(b.edges)%4 and all(map(self.held, STEPS)))
		if addr == E+16:
			check(b.direction_e is None)
			b.direction_e = int(value == 4)
			return
		check(b.direction_e is not None)
		mask = b.direction_e
		for i, pin in ((1, 9), (2, 4)):
			bits = value & (0x10001 << pin)
			check(bits in (1 << pin, 1 << (pin+16)))
			if bits == 1 << pin:
				mask |= 1 << i
		check(mask != b.direction and value & ~0x02100210 == 0)
		if b.tracing:
			b.timer_trace.append(("direction", b.clock, b.direction, mask))
		b.direction, b.direction_e = mask, None
		b.turn_masks.add(mask)


class Grid(Center):
	identity = IDENTITY
	output = GRID_BOARD
	release_id = "dev-16"
	tests = {"LOWER": "GRID"}
	size = 5
	heights = HEIGHTS
	xy_groups = XY_GROUPS
	grid_limit_us = 960_000_000
	instruction_budget = 3_000_000_000
	paired = False
	first_heights = HEIGHTS
	vertical_period = 5000
	late_node = 0

	def __init__(self, *args, **kwargs):
		super().__init__(*args, **kwargs)
		self.guard = GridGuard(self)
		self.grid = self.grid_start = self.level = self.level_phase = self.order = 0
		self.stage_group, self.settled = APPROACH, 0
		self.event_period = self.vertical_period
		self.first_stroke = self.paired
		self.direction, self.direction_e = 0, None
		self.turn_masks, self.mixed, self.at_nodes = set(), set(), []
		self.grid_groups = [0]*5
		self.d = geometry(Q5)
		self.towers = list(project(self.d, (0, 0, TOP)))
		self.targets, self.first_targets = [], []
		for i in range(len(self.heights)):
			x, y, index = point(self.size, 0, i)
			self.targets.append(((x, y, CLEARANCE), project(self.d, (x, y, self.heights[index]))))
			self.first_targets.append(project(self.d, (x, y, self.first_heights[index])))
		self.stationary = [0]*len(self.heights)
		self.first_stationary = [0]*len(self.heights)
		self.strokes = [[0]*4 for _ in self.heights]
		self.touched, self.first_touched = set(), set()
		self.late_contact = self.forced_probe = False
		self.delayed_step = False
		self.tick_at = self.tick_samples = self.idle_due = self.jump_at = self.jumps = 0
		self.reference_return = self.interval_anchor = 0
		self.trace_from = None
		self.timer_trace = deque(maxlen=128)
		self.accelerate = False

	@property
	def tracing(self):
		return self.trace_from is not None and self.trace_from <= self.grid_groups[1] <= self.trace_from+3

	def observe(self, slot):
		Prehome.observe(self, slot)
		_, symbols = usb.unpack_slot((self.output/(slot+".elf")).read_bytes(), slot)
		for symbol, hook in (("q5_grid_start", self.begin_grid), ("q5_grid_tick", self.grid_tick),
				("q5_level_tick", self.level_tick), ("q5_grid_poll", self.idle_poll),
				("q5_grid_recheck", self.recheck), ("q5_reference_tick", self.reference_tick)):
			pc = symbols[symbol] & ~1
			self.u.hook_add(UC_HOOK_CODE, hook, begin=pc, end=pc)

	def begin_grid(self, u, pc, width, context):
		check(self.window and not self.grid and not self.high and not self.contacts)
		check(len(self.enabled) == 2 and not self.heat and self.counts == REFERENCE, self.counts)
		check(self.line == (0, 0, 17322, 0, 0, TOP, 150, 300) and self.turns == [True, False, True, False])
		check(unpack("<3i", u.mem_read(u.reg_read(UC_ARM_REG_R1), 12)) == (0, 0, TOP))
		check(unpack("<3i", u.mem_read(u.reg_read(UC_ARM_REG_R2), 12)) == tuple(self.towers))
		self.grid = u.reg_read(UC_ARM_REG_R0)
		self.grid_start = self.clock

	def grid_tick(self, u, pc, width, context):
		check(self.grid and self.grid == u.reg_read(UC_ARM_REG_R0) and not self.high)
		self.event_period = self.next_period()
		elapsed = u.reg_read(UC_ARM_REG_R2)
		check(self.event_period <= elapsed <= self.event_period+1000, self.case, self.level_phase, self.event_period, elapsed)
		if self.tracing:
			self.timer_trace.append(("tick", self.clock, self.grid_groups[1], u.reg_read(UC_ARM_REG_R2)))
		self.tick_at, self.tick_samples = self.clock, len(self.sensors.samples)
		if self.settled == 3:
			self.stage_group = LIFT
		if self.case == "late approach" and self.grid_groups[0] == 3:
			check(not u.reg_read(UC_ARM_REG_R1))
			self.forced_probe = True

	def reference_tick(self, u, pc, width, context):
		if self.accelerate:
			self.reference_return = u.reg_read(UC_ARM_REG_LR) & ~1

	def next_period(self):
		if not self.paired:
			return 5000
		if self.grid_groups[0] < TRANSFER or self.settled == 3:
			return self.vertical_period
		phase = self.get(self.level) if self.level else TRAVEL
		if phase == UP:
			return self.vertical_period
		if phase != DOWN:
			return 5000
		if self.level_phase == UP or (self.level_phase == DOWN and not self.first_stroke):
			return 12000
		return self.vertical_period

	def contact_target(self):
		if self.first_stroke:
			return self.first_targets[self.order]
		if self.case == "changed second" and self.order == 0:
			x, y, _ = self.targets[0][0]
			return project(self.d, (x, y, self.first_heights[0]+21))
		return self.targets[self.order][1]

	def retracted(self, order):
		p, target = self.targets[order]
		upper = project(self.d, p)
		final = upper[0]-target[0]
		expected = [0, 0, final, final]
		if self.paired:
			first = upper[0]-self.first_targets[order][0]
			expected = [first, BACKOFF_STEPS, BACKOFF_STEPS+final-first, final]
		check(self.towers == list(upper) and self.strokes[order] == expected, order, self.strokes[order], expected, self.towers)

	def level_tick(self, u, pc, width, context):
		check(self.grid and self.grid_groups[0] == TRANSFER and not self.high and self.settled < 3)
		self.level = u.reg_read(UC_ARM_REG_R0)
		phase, _, delay, _, _, order, x, y, z = unpack("<6I3i", u.mem_read(self.level, 36))
		check(delay == self.event_period and phase in (*GRID_PHASES, SETTLE), phase, delay, self.event_period)
		previous, previous_order = self.level_phase, self.order
		self.level_phase, self.order = phase, order
		if previous == UP and phase in (TRAVEL, RETURN):
			self.retracted(previous_order)
		if phase == SETTLE:
			check((x, y, z) == (0, 0, CLEARANCE) and self.towers == list(project(self.d, (x, y, z))))
			self.settled += 1
			return
		self.stage_group = GRID_PHASES[phase]
		if phase == DOWN:
			p, _ = self.targets[order]
			if order == len(self.at_nodes):
				check((x, y, z) == p and self.towers == list(project(self.d, p)), order, (x, y, z), self.towers)
				self.at_nodes.append(p)
				self.first_stroke = self.paired
				if self.case == "nominal" and len(self.at_nodes)%self.size == 0:
					print("GRID reached", len(self.at_nodes), "of", len(self.heights), "probe positions", flush=True)
			elif previous == UP:
				check(self.paired and self.first_stroke and self.strokes[order][BACKOFF] == BACKOFF_STEPS)
				check(tuple(self.towers) == tuple(t+BACKOFF_STEPS for t in self.first_targets[order]))
				self.first_stroke = False
			target = self.contact_target()
			if (self.case == "nominal" and not self.first_stroke and order == self.late_node and
					not self.late_contact and tuple(self.towers) == target):
				# The scheduled sample read open. The next raw sample at
				# the pins closes PA11 before the reserved edge.
				check(not u.reg_read(UC_ARM_REG_R1))
				self.late_contact = True
			if u.reg_read(UC_ARM_REG_R1) & 8:
				check(tuple(self.towers) == target and (x, y) == p[:2])
				samples = self.first_stationary if self.first_stroke else self.stationary
				samples[order] += 1
		if phase == UP and previous == DOWN:
			samples = self.first_stationary if self.first_stroke else self.stationary
			check(samples[order] == 3 and tuple(self.towers) == self.contact_target(), samples[order], order)

	def idle_poll(self, u, pc, width, context):
		# Advance the modeled clock only in the wait after a new cold
		# window. Run each ADC, USB, input check and GPIO write in ARM.
		# The accelerated trace cannot detect a transient that begins
		# and ends between the modeled input samples.
		if (self.accelerate and self.interval_anchor and self.tick_at and self.jump_at != self.tick_at and
				len(self.sensors.samples)-self.tick_samples >= 32):
			self.idle_due, self.jump_at = self.interval_anchor+self.next_period(), self.tick_at

	def recheck(self, u, pc, width, context):
		if self.tracing:
			self.timer_trace.append(("recheck", self.clock, u.reg_read(UC_ARM_REG_R1)))
		if self.case == "late deadline" and self.grid_groups[0] == 3 and not self.delayed_step:
			# The tick scheduled a pulse and read the pins open. Put
			# more than the remaining slack before the next timer read.
			check(not u.reg_read(UC_ARM_REG_R1) and not self.high)
			self.delayed_step = True
			self.clock += 1200

	def time_step(self):
		if self.idle_due:
			if self.idle_due-self.clock > 200:
				self.clock = self.idle_due-200
				self.jumps += 1
			self.idle_due = 0
		super().time_step()
		if self.case == "UART cancel" and self.grid_groups[0] == 3 and not self.broken:
			self.broken = True
			self.rx.append((ord("M"), 0))
		if self.case == "repeat UART cancel" and self.strokes[0][REPEAT_SEEK] == 3 and not self.broken:
			self.broken = True
			self.rx.append((ord("M"), 0))
		if self.case == "cold rail" and self.grid_groups[0] == 3:
			self.sensors.inputs[11] = 4095

	def read(self, u, access, addr, width, value, context):
		if self.window and self.grid and addr == A+8:
			if self.case == "late XY" and self.level_phase == TRAVEL and self.get(self.level) == DOWN:
				self.forced_probe = True
			active = self.forced_probe
			if self.level_phase in (DOWN, UP):
				target = self.contact_target()
				left = self.towers[0]-target[0]
				check(left >= 0 and all(a-b == left for a, b in zip(self.towers, target)))
				active = left <= (3 if self.level_phase == UP else 0)
				if self.case == "missing release" and self.first_stroke and self.level_phase == UP:
					active = True
				if self.case == "nominal" and not self.first_stroke and self.order == self.late_node and not self.late_contact:
					active = False
				if active:
					hits = self.first_touched if self.first_stroke else self.touched
					hits.add(self.order)
			self.contacts = (self.contacts & ~8) | (8 if active else 0)
		super().read(u, access, addr, width, value, context)
		if addr == COUNTER and self.grid and self.reference_return:
			# The caller samples its next interval after q5_reference_tick
			# returns. Wake the idle poll one scheduled interval later.
			pc = u.reg_read(UC_ARM_REG_PC)
			if self.reference_return <= pc < self.reference_return+24:
				self.interval_anchor = self.clock
				self.reference_return = 0
		if addr in (COUNTER, USART+4) and self.tracing:
			self.timer_trace.append(("timer" if addr == COUNTER else "UART", self.clock,
				f"{u.reg_read(UC_ARM_REG_PC):08x}", f"{u.reg_read(UC_ARM_REG_LR):08x}", self.get(addr, width)))

	def write(self, u, access, addr, width, value, context):
		check(addr != USART+4 or not self.window, "UART report while drives were armed")
		super().write(u, access, addr, width, value, context)

	def group(self, mask):
		stage = self.stage_group
		directions = self.direction
		self.guard.held_together((port, pin, bool(directions & (1 << bit))) for bit, (port, pin) in enumerate(DIRECTIONS))
		if stage == XY:
			step, positive = unpack("<II", self.u.mem_read(self.level+12, 8))
			check(not self.contacts & 8 and step == mask and positive & mask == directions & mask)
			if directions & mask and mask & ~directions:
				self.mixed.add((mask, directions & mask))
		else:
			check(mask == 7 and directions == (7 if stage in (PROBE_UP, LIFT) else 0))
			if stage != PROBE_UP:
				check(not self.contacts & 8, "Downward or lift edge while PA11 was closed")
			if stage == PROBE_DOWN:
				hits = self.first_touched if self.first_stroke else self.touched
				check(self.order not in hits, "Descent resumed after PA11 contact")
				stroke = FIRST_SEEK if self.first_stroke else REPEAT_SEEK
				self.strokes[self.order][stroke] += 1
			if stage == PROBE_UP:
				stroke = BACKOFF if self.first_stroke else RETRACT
				self.strokes[self.order][stroke] += 1
				check(not self.first_stroke or self.strokes[self.order][BACKOFF] <= BACKOFF_STEPS)
		prior_stage, prior_clock, _, _ = self.groups[-1]
		check(self.clock > prior_clock)
		if prior_stage >= APPROACH:
			check(self.clock-prior_clock >= self.event_period, prior_stage, stage, self.clock-prior_clock, self.event_period)
		if prior_stage == stage and stage in (APPROACH, LIFT):
			check(self.clock-prior_clock <= self.event_period+2000, stage, self.clock-prior_clock)
		self.groups.append([stage, self.clock, mask, len(self.sensors.samples)])
		self.grid_groups[stage-APPROACH] += 1
		for i in range(3):
			if mask & (1 << i):
				self.towers[i] += 1 if directions & (1 << i) else -1
		if stage == APPROACH and self.grid_groups[0] == TRANSFER:
			check(self.towers == list(project(self.d, (0, 0, CLEARANCE))))
			if self.case == "nominal":
				print("GRID clearance reached after", TRANSFER, "approach groups", flush=True)


class GridTen(Grid):
	identity = "FIRMWARE_NAME:OpenQ5 F103 DEV-17"
	output = GRID_TEN
	release_id = "dev-17"
	size = 10
	heights = HEIGHTS_10
	xy_groups = 149898
	grid_limit_us = 1_920_000_000
	instruction_budget = 6_000_000_000
	paired = True
	first_heights = FIRST_HEIGHTS_10
	vertical_period = 4000
	# Nodes 1 and 2 use the exact repeat limits. Use an interior
	# stroke for the contact that arrives after the scheduled read.
	late_node = 2


def fixture(raw, names, slot="A", *, model=Grid):
	with patch.object(ref.board, "IDENTITY", model.identity):
		b = model(raw, names, "LOWER", "grid test").boot(slot)
	b.events = WriteCount(len(b.events))
	b.put(ref.RCC+0x24, 1 << 29, 4)
	ref.board.profile(b, b"grid=13\nrim=89\n", jobs=0)
	b.observe(slot)
	return b


def preflight(raw, names, *, model=Grid):
	b = fixture(raw, names, model=model)
	for command in ("BENCH GRID 5", "BENCH GRID 10", "BENCH GRID 13", "G28", "G33", "G1 Z10", "M104 S100"):
		b.expect(command, "Error:Command disabled")
	rows = b.send()
	check(rows[-1] == "Error:Bench blocked CHECK PROBE", rows)
	check(not b.watch and not b.grid and not b.edges and not b.enabled and not b.heat)
	b = fixture(raw, names, model=model)
	check(b.sample_probe(8, 8, 0, 0) == "PROBE OPEN HITS 1  RELEASES 1")
	e = b.bus.bytes
	pack_into("<f", e, 881, 213.9)
	e[104] = 0
	e[104] = sum(e[:1100]) & 255
	rows = b.send()
	check(rows[-1] == "Error:Bench blocked GRID PROFILE", rows)
	check(not b.watch and not b.grid and not b.edges and not b.enabled and not b.heat)
	print("PASS GRID admission, saved frame, probe history and rejected motion commands", flush=True)


def run_grid(b, reason):
	check(b.sample_probe(8, 8, 0, 0) == "PROBE OPEN HITS 1  RELEASES 1")
	settings = bytes(b.bus.bytes)
	rows = b.send(budget=b.instruction_budget)
	ok = reason == "OK"
	check(rows[:3] == ["CHECKING LOCKED", "SAMPLING LOCKED", "WAIT PANEL"] and rows[5] == "START", rows)
	check(rows[6:11] == [f"{phase} X:{x} Y:{y} Z:{z}" for phase, (x, y, z) in zip(b.phases, REFERENCE)], rows)
	approach, xy, down, up, lift = b.grid_groups
	count = len(b.heights) if ok else 0
	check(rows[11] == f"GRID IN:{approach} XY:{xy} DOWN:{down} UP:{up} OUT:{lift} COUNT:{count}", rows)
	expected = []
	if ok:
		for row in range(b.size):
			start = row*b.size
			expected.append(f"ROW {row} Z:"+" ".join(map(str, b.heights[start:start+b.size])))
	check(rows[12:-2] == expected, rows)
	check(rows[-2].startswith("WINDOWS ") and rows[-2].endswith(" GUARD "+reason), rows)
	check(rows[-1] == f"{'DONE' if ok else 'ABORT'} GROUPS {len(b.groups)} LOCKED RESET", rows)
	check(b.watch == ref.WATCHDOG and b.cleared and b.reset_pending and not b.window and not b.high)
	check(not b.heat and not b.erase and not b.program and bytes(b.bus.bytes) == settings)
	check(b.dry_end-b.dry_start == 5120 and len(b.refresh) == len(b.groups)//32)
	check(b.clock-b.refresh[-1] < 960000 and len(b.edges) == 4*len(b.groups))
	for (_, _, _, prior), (_, _, _, current) in zip(b.groups, b.groups[1:]):
		check(current-prior >= 32)
	# The final UART store may replay once when Unicorn resumes it.
	writes, output = len(b.events), bytes(b.tx)
	b.rx.extend((byte, 0) for byte in b"BENCH GRID\n")
	pending = len(b.rx)
	b.u.emu_start(b.u.reg_read(UC_ARM_REG_PC) | 1, 0, count=1024)
	check(len(b.events) == writes and len(b.rx) == pending and bytes(b.tx).rstrip(b"\n") == output.rstrip(b"\n"))
	b.guard.check_idle()
	return rows


def faults(raw, names, *, model=Grid):
	for case, reason in (("late approach", "GRID INPUT"), ("UART cancel", "LINK"), ("cold rail", "ADC RAIL"),
			("late deadline", "GRID DEADLINE")):
		b = fixture(raw, names, model=model)
		b.case = case
		run_grid(b, reason)
		check(b.grid_groups == [3, 0, 0, 0, 0] and not b.level and not b.at_nodes)
		check(b.delayed_step == (case == "late deadline"))
		print("PASS GRID", case, "locked after three approach groups", flush=True)


def lateral_fault(raw, slots, names, *, model=Grid):
	b = fixture(ref.slot_b(raw, slots["B"]), names, "B", model=model)
	b.case, b.accelerate = "late XY", True
	run_grid(b, "GRID INPUT")
	check(b.grid_groups[0] == TRANSFER and b.grid_groups[1] > 0 and b.grid_groups[2:] == [0, 0, 0])
	check(b.forced_probe and not b.at_nodes and not b.touched)
	check(0 < max(abs(a-c) for a, c in zip(b.towers, project(b.d, b.targets[0][0]))) <= 1)
	print("PASS GRID late XY on slot B, one group before the first probe position", flush=True)


def paired_faults(raw, slots, names):
	for case, reason, repeat in (("missing release", "GRID STUCK", 0), ("changed second", "GRID REPEAT", 139),
			("repeat UART cancel", "LINK", 3)):
		if case == "changed second":
			b = fixture(ref.slot_b(raw, slots["B"]), names, "B", model=GridTen)
		else:
			b = fixture(raw, names, model=GridTen)
		b.case, b.accelerate = case, True
		run_grid(b, reason)
		first = CLEARANCE-FIRST_HEIGHTS_10[0]
		check(b.strokes[0] == [first, BACKOFF_STEPS, repeat, 0], case, b.strokes[0])
		check(b.grid_groups[0] == TRANSFER and b.grid_groups[1] > 0)
		check(b.grid_groups[2:] == [first+repeat, BACKOFF_STEPS, 0], case, b.grid_groups)
		check(b.first_stationary[0] == 3 and not b.stationary[0] and len(b.at_nodes) == 1)
		print("PASS paired GRID", case, "locked with no published readings", flush=True)


def nominal(raw, names, *, trace_from=None, model=Grid):
	b = fixture(raw, names, model=model)
	b.case, b.accelerate = "nominal", True
	b.trace_from = trace_from
	try:
		rows = run_grid(b, "OK")
	finally:
		for event in b.timer_trace:
			print(event, flush=True)
	extra = BACKOFF_STEPS if b.paired else 0
	descent = sum(CLEARANCE+extra-z for z in b.heights)
	check(b.grid_groups == [TRANSFER, b.xy_groups, descent, descent, TRANSFER], b.grid_groups)
	check(b.towers == list(project(b.d, (0, 0, TOP))) and not b.contacts)
	count = len(b.heights)
	check(b.stationary == [3]*count and b.late_contact and b.touched == set(range(count)) and len(b.at_nodes) == count)
	if b.paired:
		check(b.first_stationary == [3]*count and b.first_touched == set(range(count)))
	check(all(any(mask & axis for mask, _ in b.mixed) for axis in (1, 2, 4)) and b.settled == 3, b.mixed)
	scan = rows[-2].split()
	windows = int(scan[1])
	check(len(b.sensors.samples)-b.active_start == 32*windows and windows > len(b.groups))
	check(scan[4] == "MAXUS" and 0 < int(scan[5]) < 4000 and b.jumps)
	grid_us = b.clock-b.grid_start
	check(0 < grid_us < b.grid_limit_us, grid_us, b.grid_limit_us)
	print("PASS GRID", rows[11], "watchdog refreshes", len(b.refresh), "ADC windows", windows,
		"idle clock advances", b.jumps, "grid elapsed us", grid_us, flush=True)
	for row in rows:
		print(row, flush=True)
	return rows


def verify(raw, slots, names):
	preflight(raw, names)
	faults(raw, names)
	lateral_fault(raw, slots, names)
	nominal(raw, names)


def verify_ten(raw, slots, names):
	preflight(raw, names, model=GridTen)
	faults(raw, names, model=GridTen)
	lateral_fault(raw, slots, names, model=GridTen)
	paired_faults(raw, slots, names)
	return nominal(raw, names, model=GridTen)


if __name__ == "__main__":
	verify(*images(False, revision=16))
