# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Exercise DEV-18 on the linked slots with a modeled PLL, SysTick and GPIO."""
from itertools import pairwise
from struct import pack_into
from unittest.mock import patch

from bench_client import check_reference
from center_board_test import Center
from diagnostic_devices import ADC
from diagnostic_f103 import check
from diagnostic_gpio import Guard, RCC
from diagnostic_test import USART
from firmware_bench_test import COUNTER, WATCHDOG
from firmware_f103 import FAST_PROBE, images
from fast_route_test import ramp, run as fast_route
import reference_test as ref
from two_pass_test import Prehome

IDENTITY = "FIRMWARE_NAME:OpenQ5 F103 DEV-18"
FLASH_ACR, CFGR = 0x40022000, RCC+4
PLL = 14 << 18
DIV = (6 << 8) | (2 << 14)
MASK = 0xffffff
RELAXED_RELEASES = ("dev-20", "dev-21", "dev-22", "dev-23", "dev-24", "dev-25", "dev-26", "dev-27", "dev-28", "dev-29")


class FastGuard(ref.TowerGuard):
	def write(self, addr, value):
		b = self.board
		if b.window and b.which == "TIMER":
			self.check_idle()
			if addr == RCC+0x14 and value == 20:
				b.window = False
			return Guard.write(self, addr, value)
		return super().write(addr, value)


class Fast(Prehome):
	release_id = "dev-18"
	output = FAST_PROBE
	sample_probe = Center.sample_probe
	ticks_per_us = 8
	watch_clock_report = ()

	def __init__(self, *args, **kwargs):
		super().__init__(*args, **kwargs)
		self.guard = FastGuard(self)
		self.fast = self.fraction = self.prev_samples = self.calibrated_at = 0
		self.changes = []
		self.started_with = 0
		self.closed = self.chatter = 0

	def switches(self):
		super().switches()
		if self.fault == "chatter" and self.stage == 0 and self.contacts & 4 and not self.closed:
			self.closed = self.clock

	def clock_write(self, addr, width, value):
		if addr == FLASH_ACR:
			self.guard.check_idle()
			check(not self.enabled and not self.changes and value == 18)
			self.changes.append(("latency", value))
			return True
		if addr == RCC:
			self.guard.check_idle()
			check(self.get(CFGR) == PLL and value & (1 << 24))
			self.changes.append(("pll", value))
		if addr == CFGR:
			self.guard.check_idle()
			check(self.get(FLASH_ACR) & 31 == 18)
			check(not self.get(RCC+0x14) & 1024 and not self.get(ADC+8))
			check(self.get(RCC+0x14) & 256, "FSMC lost its clock")
			expected = (PLL, PLL | DIV, PLL | DIV | 2)
			check(value == expected[sum(tag == "bus" for tag, _ in self.changes)])
			self.changes.append(("bus", value))
			if value & 2:
				check(self.get(RCC) & (1 << 25))
				self.started_with = self.get(COUNTER)
				self.fast = 1
		return False

	def write(self, u, access, addr, width, value, context):
		if self.watch == WATCHDOG:
			if self.clock_write(addr, width, value):
				return
			if addr == ADC+12 and value == 45:
				check(self.fast and self.sensors.cleared == 4 and not self.enabled)
				self.calibrated_at = self.prev_samples = len(self.sensors.samples)
			if addr == ADC+8 and value & (1 << 22):
				check(self.calibrated_at and self.get(ADC+12) == 45)
		super().write(u, access, addr, width, value, context)

	def fast_time(self):
		# This is a timing model. Charge 350 us for 32 conversions and
		# touch at the next time read. The real scan is measured by WATCH.
		new = len(self.sensors.samples)-self.prev_samples
		advance = 25
		if new >= 32:
			check(new == 32)
			self.prev_samples += new
			advance = 350
			if self.fault == "overrun" or self.fault == "late active" and len(self.groups) >= 64:
				advance = 1251 if self.release_id in RELAXED_RELEASES else 526
		self.clock += advance
		self.fast += advance*self.ticks_per_us
		self.put(COUNTER, (self.started_with-self.fast) & MASK, 4)
		if self.which != "TIMER" and self.clock-self.ping >= 50000 and self.fault != "drop fast":
			self.rx.append((ord("."), 0))
			self.ping = self.clock
		if self.timestamp:
			self.heard, self.timestamp = self.clock, False
		if self.fault == "rail fast" and self.calibrated_at:
			self.sensors.inputs[11] = 4095
		if self.stage == 0 and self.closed:
			if 500 <= self.clock-self.closed < 6500:
				self.contacts &= ~4
				self.chatter += 1
			elif self.clock-self.closed >= 6500:
				self.contacts |= 4
		if len(self.groups) >= 64:
			if self.fault == "difference":
				# Synthetic 23.9 / 18.8 C. This reproduces the observed
				# difference, not a reconstruction of the raw samples.
				self.sensors.inputs.update({11: 3920, 10: 3952})
			if self.fault == "stop active" and not self.broken:
				self.broken = True
				self.rx.append((ord("M"), 0))
			if self.fault == "clock lost":
				self.put(CFGR, self.get(CFGR) | (1 << 8), 4)

	def clock_read(self, addr, width):
		if addr == FLASH_ACR:
			check(width == 4)
			return True
		if addr == RCC and self.get(RCC) & (1 << 24) and self.fault != "pll":
			self.put(addr, self.get(addr) | (1 << 25), 4)
		if addr == CFGR and self.fast and self.fault != "switch clock":
			self.put(addr, self.get(addr) | 8, 4)
		return False

	def read(self, u, access, addr, width, value, context):
		if self.watch == WATCHDOG:
			if self.clock_read(addr, width):
				return
			if addr == ADC+12:
				check(width == 4 and self.fast and self.get(addr) == 45)
				return
			if addr == USART+8:
				check(width == 2 and self.get(addr, 2) == 69)
				return
			if addr == COUNTER and self.fast:
				self.fast_time()
				return
			if addr == USART:
				self.empty = 0
		super().read(u, access, addr, width, value, context)
		if addr == USART and self.watch == WATCHDOG and self.fault != "busy":
			self.put(addr, self.get(addr, 2) | 64, 2)


def fixture(image, slot="A", which="TIMER", fault="normal"):
	raw, slots, names = image
	source = raw if slot == "A" else ref.slot_b(raw, slots["B"])
	with patch.object(ref.board, "IDENTITY", IDENTITY):
		b = Fast(source, names, which, fault).boot(slot)
	ref.board.profile(b, b"grid=10\n", jobs=0)
	b.sensors.inputs.update({10: 3944, 11: 3936})
	if which != "TIMER":
		b.put(RCC+0x24, 1 << 29, 4)
		b.observe(slot)
	return b


def recheck(data):
	data[104] = 0
	data[104] = sum(data[:1100]) & 255


def locked(image, slot="A"):
	b = fixture(image, slot)
	# Valid number, but not the saved checksum. Also reject a missing
	# or non-finite speed even if the rest of the profile is intact.
	data = b.bus.bytes
	data[104] ^= 1
	b.expect("SPEEDS?", "EEPROM CHECKSUM", "ok")
	for probe in (0.0, float("nan")):
		pack_into("<f", data, 0x32c, probe)
		pack_into("<f", data, 0x348, 30.0)
		recheck(data)
		b.expect("SPEEDS?", "EEPROM SPEEDS", "ok")
	pack_into("<f", data, 0x32c, 2.0)
	recheck(data)
	before = bytes(b.bus.bytes)
	b.expect("SPEEDS?", "SAVED MM/S HOME XY PROBE 30.000 30.000 2.000", "ok")
	rows = b.send()
	check(rows[0] == "CHECKING LOCKED" and rows[-1] == "DONE TIMER 0 LOCKED RESET", rows)
	stats = " SLOW 0 LATE 0 LAGUS 0" if b.release_id in RELAXED_RELEASES else ""
	check(rows[1:-1] == [*b.watch_clock_report, "WINDOWS 160 SINGLE 0 MAXUS 350 D10 11"+stats+" GUARD OK"], rows)
	check(len(b.sensors.samples)-b.calibrated_at == 160*32)
	check(not b.enabled and not b.edges and not b.heat and not b.erase and not b.program)
	check(bytes(b.bus.bytes) == before and not b.refresh and b.reset_pending)
	print("PASS", slot, "read-only speed report, fast locked WATCH and 160 complete paired windows", flush=True)


def disarmed(b):
	check(b.reset_pending and b.watch == WATCHDOG and not b.window and not b.high)
	check(not b.heat and not b.erase and not b.program and len(b.edges) == 4*len(b.groups))
	# The stop byte arrives after pulse 64, before its link check.
	# In that case the second watchdog refresh must not occur.
	verified = len(b.groups)-int(b.fault == "stop active")
	check(len(b.refresh) == verified//32, b.fault, b.refresh, verified)
	b.guard.check_idle()


def refusals(image):
	for action in ("GRID", "CENTER"):
		b = fixture(image, "A", "LOWER")
		b.tests = {"LOWER": action}
		check(b.send(budget=140000000) == ["CHECKING LOCKED", "Error:Bench blocked CHECK PROBE"])
		check(not b.enabled and not b.watch and not b.directions and not b.edges and not b.heat)
	for fault, reason in (("pll", "CLOCK"), ("switch clock", "CLOCK"), ("busy", "CLOCK"),
			("rail fast", "ADC RAIL"), ("overrun", "FAST SAMPLE TIME"), ("drop fast", "LINK")):
		motion = fault == "drop fast"
		b = fixture(image, "B", "LOWER" if motion else "TIMER", fault)
		rows = b.send()
		check(rows[-1] == "ABORT "+("GROUPS" if motion else "TIMER")+" 0 LOCKED RESET", rows)
		check(rows[-2].endswith(" GUARD "+reason), rows)
		if fault == "overrun":
			check((" MAXUS 1251 " if b.release_id in RELAXED_RELEASES else " MAXUS 526 ") in rows[-2])
		if motion:
			check(rows[-3] == "FAST US SEEK:0/0 LEVEL:0/0 MAX:0" and b.authorized, rows)
		check(not b.groups and not b.enabled and not b.directions)
		disarmed(b)
	print("PASS missing probe, clock switch, PLL, UART, rail, sample overrun and stale link blocked before enable", flush=True)


def motion(image, slot, fault):
	b = fixture(image, slot, "LOWER", fault)
	b.distance = [146, 88, 62]
	rows = b.send(budget=170000000)
	check(rows[:3] == ["CHECKING LOCKED", "SAMPLING LOCKED", "WAIT PANEL"] and rows[5] == "START", rows)
	check(b.cleared and b.authorized and len(b.enabled) == 2 and b.dry_end-b.dry_start == 160*32)
	check(b.calibrated_at == b.active_start and b.groups[0][3] >= b.calibrated_at+163*32)
	check(all(t2-t1 >= 625 and n2-n1 >= 32 for (_, t1, _, n1), (_, t2, _, n2) in pairwise(b.groups)))
	disarmed(b)
	# Count qualifying intervals from GPIO writes, independently of
	# the values accumulated in the linked firmware after those writes.
	first = [t for phase, t, _, _ in b.groups if phase == 0]
	fast = [y-x for i, (x, y) in enumerate(pairwise(first), 1) if ramp(i-1) == ramp(i) == 625]
	check(fast and rows[-3] == f"FAST US SEEK:{len(fast)}/{sum(fast)} LEVEL:0/0 MAX:{max(fast)}", rows)
	return b, rows


def home(image):
	b, rows = motion(image, "B", "chatter")
	check(b.closed and b.chatter and b.fast > MASK and not b.contacts)
	expected = [[146, 88, 62], [160]*3, [160]*3, [186, 178, 160], [640]*3]
	check(b.counts == expected and b.turns == [True, False, True, False])
	masks = [(stage, sum(1 << i for i in range(3) if n < counts[i]))
		for stage, counts in enumerate(expected) for n in range(max(counts))]
	check(masks == [(phase, mask) for phase, _, mask, _ in b.groups])
	check(b.line == (0, 0, 17322, 0, 0, 16682, 1200, 300) and b.distance == [826, 818, 800])
	check(rows[-2:] == ["WINDOWS 1307 SINGLE 0 MAXUS 350 D10 11 GUARD OK", "DONE GROUPS 1292 LOCKED RESET"], rows)
	check(len(b.sensors.samples)-b.active_start == (160+1307)*32)
	check_reference([*rows[6:11], rows[-2]], rows[-1], (26, 18, 0), b.release_id, limit=17642)
	for stage in range(5):
		times = [t for p, t, _, _ in b.groups if p == stage]
		dt = [y-x for x, y in pairwise(times)]
		if stage == 0:
			check(dt[0] > 3500 and max(dt[54:]) < 1000)
		if stage in (1, 3):
			check(dt[158] >= ramp(159, 160) and min(dt[55:101]) < 1000)
		if stage == 2:
			check(min(dt) >= 15000)
		if stage == 3:
			check(len(dt[159:]) == 26 and min(dt[159:]) >= 15000)
		if stage == 4:
			check(times[0]-b.started >= 1444 and dt[-1] >= 1444 and min(dt) < 1000)
	print("PASS linked two-pass home through timer wrap and 6 ms chatter, slow trims, 8 mm transfer and edge report", flush=True)


def active_stops(image):
	faults = [("stop active", "LINK"), ("late active", "FAST SAMPLE TIME"), ("clock lost", "CLOCK")]
	if Fast.release_id == "dev-18":
		faults.insert(0, ("difference", "ADC DIFFERENCE"))
	for fault, reason in faults:
		b, rows = motion(image, "A", fault)
		check(len(b.groups) == 64 and rows[-1] == "ABORT GROUPS 64 LOCKED RESET", rows)
		check(rows[-2].endswith(" GUARD "+reason), rows)
		if fault == "difference":
			check(" D10 51 " in rows[-2])
		if fault == "late active":
			check((" MAXUS 1251 " if b.release_id in RELAXED_RELEASES else " MAXUS 526 ") in rows[-2])
	print("PASS stops before edge 65:", ", ".join(reason for _, reason in faults), flush=True)


def verify(image):
	fast_route(revision=int(Fast.release_id.split("-")[1]))
	for slot in ("A", "B"):
		locked(image, slot)
	refusals(image)
	active_stops(image)
	home(image)


if __name__ == "__main__":
	verify(images(True, revision=18))
