# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Exercise bed control through the linked ARM serial and GPIO paths."""
from unittest.mock import patch

from elftools.elf.elffile import ELFFile
from unicorn import UC_HOOK_CODE, arm_const as arm

import clock72_board_test as clock72
import dma_board_test as dma
import fast_board_test as fast
import firmware_f103
from diagnostic_f103 import check
from diagnostic_gpio import A, B, E, OUTPUTS, RCC, Guard
from diagnostic_test import USART, VTOR
from firmware_bench_test import CANCEL, KEY, WATCHDOG
from firmware_test import LOCKS
from usb_client import decode
from usb_f103 import PREFIX, SLOTS, unpack_slot


IDENTITY = "FIRMWARE_NAME:OpenQ5 F103 "
BED = (A, 0, 0)
BED_IDR, BED_ODR, BED_BSRR = A+8, A+12, A+16
BED_SET, BED_CLEAR = 1, 1 << 16
RESET = RCC+0x24
IWDG_RESET = 1 << 29
FAULT_AFTER_US = 80_000
WATCHDOG_MIN_US = 3200*16*1_000_000//60_000


class BedGuard(dma.DmaGuard):
	heated_motor_write = False

	def held(self, output):
		# During a validated hot motor write, the existing motor guard
		# must see PA0 at its authorized active level.
		return super().held((A, 0, 1) if self.heated_motor_write and output == BED else output)

	def check_other_outputs(self):
		check(self.remapped and all(self.held(pin) for pin in OUTPUTS if pin != BED),
			"Unexpected heater, motor enable or step state")

	def write(self, addr, value):
		b = self.board
		if addr == BED_BSRR and value & BED_SET:
			check(value == BED_SET and not b.bed_requested, "Unexpected PA0 write", hex(value))
			check(b.authorized and b.pressed and b.released and b.cleared and b.watch == WATCHDOG,
				"PA0 enabled before local approval and watchdog")
			check(b.fast and b.get(clock72.CFGR) == clock72.FAST_CFGR and not b.dma.gated,
				"PA0 enabled outside the validated clock and ADC window")
			check(not b.trial and not b.enabled and not b.directions and not b.edges and b.stop_at is None)
			self.check_idle()
			return
		if A <= addr <= E+16:
			if b.moving and addr in (B, B+4, B+16, E, E+16):
				check(b.bed_requested and self.held((A, 0, 1)), "Expected real bed high during motion")
				self.heated_motor_write = True
				try:
					return super().write(addr, value)
				finally:
					self.heated_motor_write = False
			# Retain the diagnostic restrictions on every other GPIO write,
			# even inside the authorized interval.
			return Guard.write(self, addr, value)
		super().write(addr, value)


class Board(clock72.ButtonBoard):
	release_id = "dev-25"

	def __init__(self, *args, **kwargs):
		super().__init__(*args, **kwargs)
		self.guard = BedGuard(self)
		self.bed_requested = self.trial = False
		self.bed_rise = self.watch_start = self.injected_at = self.stop_at = None
		self.bed_edges = []
		self.locked_reports = 0
		self.moving = self.soak_seeded = False
		self.motor_started_at = None

	def boot(self, name="A"):
		if self.fault != "trial":
			return super().boot(name)
		# Enter the linked application through the real monitor handoff.
		# A trial is normally started by the updater. Set its header in
		# simulated flash and leave the updater itself outside this test.
		self.protected = SLOTS[name]
		check(self.transact())
		self.put(self.protected+28, 0xffff, 2)
		self.trial = True
		u = self.u
		u.reg_write(arm.UC_ARM_REG_R0, self.protected+PREFIX)
		u.reg_write(arm.UC_ARM_REG_PC, self.names["usb_jump"])
		check(self.transact()[:2] == [IDENTITY+self.release_id.upper(), LOCKS] and self.get(VTOR) == self.protected+PREFIX)
		check(decode(self.command("Q5?")[0])[-1] == "TRIAL")
		return self

	def observe(self, slot):
		super().observe(slot)
		elf = self.output/(slot+".elf")
		_, symbols = unpack_slot(elf.read_bytes(), slot)
		stop = symbols["q5_stop"] & ~1
		self.u.hook_add(UC_HOOK_CODE, self.observe_stop, begin=stop, end=stop)
		if self.fault == "heated motion":
			with elf.open("rb") as f:
				bed, = ELFFile(f).get_section_by_name(".symtab").get_symbol_by_name("bed")
				check(bed.entry.st_size == 252, "Update soak fixture for the linked Q5Bed layout")
				self.hot_bed = bed.entry.st_value
			for name, hook in (("q5_bed_update", self.seed_soak), ("q5_reference_start", self.observe_motion)):
				address = symbols[name] & ~1
				self.u.hook_add(UC_HOOK_CODE, hook, begin=address, end=address)

	def seed_soak(self, u, pc, width, context):
		if not self.bed_requested or self.soak_seeded:
			return
		# Skip the physical warmup and three-minute soak after the actual
		# thermostat first drives PA0 high. Seed the last stable sample,
		# then let the linked controller accept the sample and transition.
		base = self.hot_bed
		check(base == u.reg_read(arm.UC_ARM_REG_R0) and self.guard.held((A, 0, 1)))
		check(self.get(base+24) == 0 and self.get(base+28) == 650 and self.get(base+36) == 255)
		check(self.get(base+160) == 1 and self.get(base+168) == 1)
		now, temperature = 181_001, 646
		# Q5Thermal last sample and bed channel temperature.
		self.put(base+12, now-101, 4)
		self.put(base+20, temperature, 4)
		# Q5Thermal.loop[1] regulator stage, start, stability and target.
		self.put(base+144, 2, 4)
		self.put(base+148, now-101, 4)
		self.put(base+152, 3 << 8 | 650 << 16, 4)
		# Q5Bed elapsed time, stable-since, accumulation and last bed sample.
		self.put(base+180, now, 4)
		self.put(base+188, 0, 4)
		self.put(base+192, 1000, 4)
		for offset in (200, 204, 208):
			self.put(base+offset, 0, 4)
		self.put(base+236, temperature, 4)
		u.reg_write(arm.UC_ARM_REG_R3, temperature)
		self.sensors.inputs[10] = 3316  # type 1, about 64.6 C
		self.soak_seeded = True

	def observe_motion(self, u, pc, width, context):
		check(self.soak_seeded and self.bed_requested and not self.enabled and not self.edges)
		check(self.get(self.hot_bed+160) == 2, "Motion before the linked controller accepts the soak")
		self.guard.check_other_outputs()
		self.moving, self.motor_started_at = True, self.clock

	def observe_stop(self, u, pc, width, context):
		if self.watch:
			check(not self.bed_requested, "q5_stop called before the PA0 clear")
			if self.moving:
				check(not self.high and self.guard.held(BED), "Shutdown entered with a step or bed still high")
				self.moving = False
			else:
				self.guard.check_idle()
			self.stop_at = self.clock

	def fast_time(self):
		prior_ping = self.ping
		super().fast_time()
		if self.bed_rise is None or self.clock-self.bed_rise < FAULT_AFTER_US:
			return
		if self.fault == "link loss" and self.ping != prior_ping:
			check(self.rx.pop() == (ord("."), 0))
			if self.injected_at is None:
				self.injected_at = prior_ping
		if self.fault == "UART cancel" and self.injected_at is None:
			self.rx.append((ord("M"), 0))
			self.injected_at = self.clock
		if self.fault == "touch active" and self.injected_at is None:
			self.sensors.touch[0xd0], self.sensors.touch[0x90] = CANCEL
			self.injected_at = self.clock
		if self.fault == "bed rail" and self.injected_at is None:
			self.sensors.inputs[10] = 4095
			self.injected_at = self.clock
		if self.fault == "response":
			# Model a slow rise from ambient to just above 30 C. Supply
			# raw ADC counts through the same DMA banks as an active run.
			steps = (self.clock-self.bed_rise)//100_000
			self.sensors.inputs[10] = 3944-min(80, 4*steps)

	def read(self, u, access, addr, width, value, context):
		if addr == BED_ODR and self.fault == "bed latch" and self.bed_requested and self.injected_at is None:
			self.put(addr, self.get(addr) & ~1, 4)
			self.injected_at = self.clock
		super().read(u, access, addr, width, value, context)
		if addr == BED_IDR and self.bed_requested:
			if self.fault == "bed level":
				check(self.get(BED_ODR) & 1, "IDR fault requires a high output latch")
				self.put(addr, self.get(addr) & ~1, 4)
				if self.injected_at is None:
					self.injected_at = self.clock
			elif self.fault == "bed latch":
				self.put(addr, self.get(addr) | 1, 4)

	def write(self, u, access, addr, width, value, context):
		if addr == KEY and self.watch == WATCHDOG:
			check(width == 4 and value == 0xaaaa and self.fast and self.authorized,
				"Unexpected watchdog refresh", self.fault, hex(value))
			check(not self.dma.gated and self.stop_at is None and not self.enabled and not self.edges)
			previous = self.refresh[-1] if self.refresh else self.watch_start
			check(0 < self.clock-previous < WATCHDOG_MIN_US, "Watchdog refresh after its minimum timeout")
			self.guard.check_other_outputs()
			check(self.guard.held((A, 0, int(self.bed_requested))))
			self.refresh.append(self.clock)
			return
		if addr == USART+4 and self.stop_at is not None:
			self.guard.check_idle()
			check(not self.bed_requested and not self.dma.gated, "Report before shutdown")
			self.locked_reports += 1
		super().write(u, access, addr, width, value, context)
		if addr == KEY and value == 0xcccc:
			self.watch_start = self.clock
		if addr == BED_BSRR and value & (BED_SET | BED_CLEAR):
			on = bool(value & BED_SET)
			check(bool(self.get(BED_ODR) & 1) == on, "GPIO model failed to apply BSRR")
			if on != self.bed_requested:
				self.bed_edges.append((self.clock, on))
				if on and self.bed_rise is None:
					self.bed_rise = self.clock
			self.bed_requested = on


def fixture(image, slot="A", command="CHECKBED", fault="normal"):
	b = fast.fixture(image, slot, "LOWER", fault)
	b.tests = {"LOWER": command}
	return b


def no_motion(b):
	check(not b.enabled and not b.directions and not b.edges and not b.groups)
	check(not b.erase and not b.program and b.locked and not b.keys)
	b.dma_idle()


def preflight(image):
	for slot in ("A", "B"):
		b = fixture(image, slot)
		for command in ("M104 S60", "M140 S65", "M190 S65", "M303 E-1 S65", "M42 P0 S255",
				"BENCH BED", "BENCH CHECKBED 65", "BENCH HOTRINGS 65", "G28", "G29"):
			b.expect(command, "Error:Command disabled")
		b.sensors.inputs[10] = 3600
		check(b.send() == ["CHECKING LOCKED", "Error:Bench blocked SENSOR"])
		check(not b.watch and not b.bed_edges and not b.authorized and not b.fast)
		no_motion(b)
		b = fixture(image, slot, "HOTRINGS")
		check(b.send() == ["CHECKING LOCKED", "Error:Bench blocked CHECK PROBE"])
		check(not b.watch and not b.bed_edges and not b.authorized and not b.fast)
		no_motion(b)
		b = fixture(image, slot, fault="trial")
		for command in ("BENCH CHECKBED", "BENCH HOTRINGS"):
			b.expect(command, "Error:Trial active")
		check(not b.watch and not b.bed_edges and not b.authorized and not b.fast)
		no_motion(b)
	b = fixture(image)
	b.put(RESET, 0, 4)
	check(b.send() == ["CHECKING LOCKED", "Error:Bench blocked WATCHDOG CHECK"])
	check(not b.watch and not b.bed_edges and not b.fast)
	no_motion(b)
	for fault, reason in (("cancel", "PANEL CANCEL"), ("no link", "PANEL LINK")):
		b = fixture(image, fault=fault)
		rows = b.send(budget=170_000_000)
		check(rows == ["CHECKING LOCKED", "SAMPLING LOCKED", "WAIT PANEL", "Error:Bench blocked "+reason], rows)
		check(not b.watch and not b.bed_edges and not b.authorized and not b.fast)
		no_motion(b)
	print("PASS both slots deny unconfirmed, warm, unproved probe and arbitrary commands; panel and watchdog gates", flush=True)


def run(b, reason, *, groups=0):
	before = bytes(b.bus.bytes)
	rows = b.send(budget=260_000_000)
	check(rows[:3] == ["CHECKING LOCKED", "SAMPLING LOCKED", "WAIT PANEL"] and rows[5] == "START", rows)
	check(b.authorized and b.watch and b.reset_pending and not b.window, rows)
	check(b.stop_at is not None and b.locked_reports and not b.bed_requested, rows)
	check(rows[-1] == ("DONE" if reason == "OK" else "ABORT")+f" GROUPS {groups} LOCKED RESET", rows)
	check(rows[-2].endswith(" GUARD "+reason), rows)
	check(any(row.startswith("BED MS:") for row in rows), rows)
	check(not any(row.startswith(("ROW ", "RING ")) for row in rows), rows)
	check(bytes(b.bus.bytes) == before)
	if groups:
		check(len(b.groups) == groups and len(b.edges) == 4*groups and not b.high)
		check(not b.erase and not b.program and b.locked and not b.keys)
		b.dma_idle()
	else:
		no_motion(b)
	return rows


def active_stops(image):
	b = fixture(image, fault="watchdog")
	run(b, "WATCHDOG")
	check(b.watch == WATCHDOG[:4] and not b.bed_edges and not b.fast)
	for slot, mode, fault, reason in (
			("A", "CHECKBED", "bed level", "BED PINS"), ("B", "CHECKBED", "bed latch", "BED PINS"),
			("B", "CHECKBED", "bed rail", "ADC RAIL"), ("A", "CHECKBED", "touch active", "PANEL"),
			("A", "CHECKBED", "link loss", "LINK"), ("B", "HOTRINGS", "UART cancel", "LINK")):
		b = fixture(image, slot, mode, fault)
		if mode == "HOTRINGS":
			check(b.sample_probe(8, 8, 0, 0) == "PROBE OPEN HITS 1  RELEASES 1")
		run(b, reason)
		check(b.watch == WATCHDOG and b.fast and b.injected_at is not None, fault)
		check([on for _, on in b.bed_edges] == [True, False], fault, b.bed_edges)
		(on, _), (off, _) = b.bed_edges
		check(on <= b.injected_at <= off <= b.stop_at, fault, b.bed_edges)
		limit = 550_000 if fault == "link loss" else 8_000
		check(off-b.injected_at < limit, fault, off-b.injected_at)
	print("PASS bed-only warmup on both slots, latch, readback, UART, touch and ADC faults lock before report", flush=True)


def response(image):
	b = fixture(image, fault="response")
	rows = run(b, "OK")
	check([on for _, on in b.bed_edges] == [True, False] and b.refresh, rows)
	(on, _), (off, _) = b.bed_edges
	check(300_000 < off-on <= 10_000_000 and b.stop_at-off >= 9_900_000, b.bed_edges, b.stop_at, rows)
	check(any(row.startswith("HEAT MS:") for row in rows), rows)
	from bed_client_test import replay_check
	replay_check(rows)
	print("PASS simulated CHECKBED response and cooling observation with one PA0 pulse interval", flush=True)


def heated_motion(image):
	b = fixture(image, "A", "HOTRINGS", "heated motion")
	check(b.sample_probe(8, 8, 0, 0) == "PROBE OPEN HITS 1  RELEASES 1")
	b.dma.inject("high rail", group=8)
	rows = run(b, "ADC RAIL", groups=8)
	check(b.soak_seeded and len(b.enabled) == 2 and b.dma.injected == 1, rows)
	check([mask for _, _, mask, _ in b.groups] == [7]*8, b.groups)
	check([on for _, on in b.bed_edges] == [True, False], rows, b.bed_edges)
	(on, _), (off, _) = b.bed_edges
	check(on < b.motor_started_at <= b.groups[0][1] <= b.groups[-1][1] < off <= b.stop_at, rows)
	check(any(row.startswith("RINGS IN:") and row.endswith(" COUNT:0") for row in rows), rows)
	print("PASS synthetic HOTRINGS soak handoff, eight real ARM pulse groups under bed duty, ADC abort", flush=True)


def verify(image, *, directory=None, revision=25):
	# At the slowest specified LSI, even a stall immediately after
	# a watchdog refresh must end before a single SysTick wrap.
	check(3200*16*9_000_000 < 30_000*(1 << 24) <= 3600*16*9_000_000)
	check(revision in (25, 26, 27, 28, 29))
	release = f"dev-{revision}"
	with clock72.watchdog_schedule(revision), patch.object(Board, "output", directory or firmware_f103.TARGETS[revision][0]), \
			patch.object(Board, "release_id", release), patch.object(fast, "Fast", Board), \
			patch.object(fast, "IDENTITY", IDENTITY+release.upper()):
		preflight(image)
		active_stops(image)
		heated_motion(image)
		response(image)


if __name__ == "__main__":
	verify(firmware_f103.images(revision=25))
