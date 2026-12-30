# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Check the cold input filter and stop reports on the linked DEV-08 slots."""
import sys
from unittest.mock import patch

import descent_test as previous
import development_test as dev
from diagnostic_f103 import check
from diagnostic_gpio import RCC
from diagnostic_test import USART
from firmware_bench_test import COUNTER, WATCHDOG
from firmware_f103 import SENSING, images
import firmware_test as board

IDENTITY = "FIRMWARE_NAME:OpenQ5 F103 DEV-08"


class Sensing(dev.Development):
	def boot(self, name="A"):
		with patch.object(dev, "IDENTITY", IDENTITY), patch.object(dev, "NEXT", SENSING):
			return super().boot(name)


class Window(previous.Direction):
	output = SENSING

	def __init__(self, *args, **kwargs):
		self.dry = False
		self.dry_start = self.dry_end = self.dry_clock = self.active_start = 0
		super().__init__(*args, **kwargs)

	def read(self, u, access, addr, width, value, context):
		if self.dry:
			if addr == COUNTER:
				self.dry_clock += 250
				if self.fault == "dry time" and self.dry_clock == 750:
					self.dry_clock += 4000
				if self.fault == "dry link" and self.dry_clock == 750:
					self.rx.append((ord("M"), 0))
				if self.fault == "dry switch":
					self.contacts = 1
				self.put(addr, (-self.dry_clock) & 0xffffff, 4)
				return
			if addr == USART:
				self.empty = 0
		super().read(u, access, addr, width, value, context)

	def burst(self, start):
		# Use the extremes from separate post-reset reads on opposite
		# channels. This synthetic order was not captured on the Q5.
		if self.fault == "noise":
			for i in range(160):
				self.sensors.glitches[start+32*i+1] = 3976
				self.sensors.glitches[start+32*i+2] = 3903

	def write(self, u, access, addr, width, value, context):
		super().write(u, access, addr, width, value, context)
		if addr != USART+4 or value != 10:
			return
		row = bytes(self.tx).splitlines()[-1]
		if row == b"SAMPLING LOCKED":
			check(not self.watch and not self.enabled and not self.directions)
			self.dry = True
			self.dry_start = len(self.sensors.samples)
			self.burst(self.dry_start)
			if self.fault == "dry timeout":
				self.sensors.failed = self.dry_start+32
			if isinstance(self.fault, tuple):
				index, count = self.fault
				self.sensors.glitches[self.dry_start+index] = count
			if self.fault == "dry cold":
				self.sensors.inputs.update({10: 3976, 11: 3976})
			if self.fault == "dry difference":
				self.sensors.inputs[10] = 3952
		elif row == b"WAIT PANEL" or row.startswith(b"WINDOWS "):
			if self.dry:
				self.guard.check_idle()
				check(not self.authorized and not self.enabled and not self.watch and not self.directions)
				self.dry_end = len(self.sensors.samples)
				self.dry = False
		elif row == b"START":
			self.active_start = len(self.sensors.samples)
			self.burst(self.active_start)
			if self.fault == "first rail":
				self.sensors.glitches[self.active_start+32] = 4095
			if self.fault == "last hot":
				self.sensors.glitches[self.active_start+160*32] = 3846
			if self.fault == "active timeout":
				self.sensors.failed = self.active_start+33

	def time_step(self):
		super().time_step()
		# Preserve the counter offset across the scan and local hold.
		self.put(COUNTER, (-self.clock-self.dry_clock) & 0xffffff, 4)
		if self.phase == "run" and self.clock-self.start_time > 80000 and self.fault == "difference":
			self.sensors.inputs[10] = 3952


def fixture(raw, names, fault=None, *, timer=False, lcd=0x8552):
	with patch.object(previous, "Direction", Window), patch.object(previous, "IDENTITY", IDENTITY):
		b = previous.fixture(raw, names, fault, timer=timer, lcd=lcd)
	if fault == "noise" or isinstance(fault, tuple):
		b.sensors.inputs.update({10: 3944, 11: 3936})
	return b


def locked(raw, names):
	for f in (None, "noise"):
		b = fixture(raw, names, f)
		rows = b.command("BENCH SENSE")
		check(rows[:2] == ["CHECKING LOCKED", "SAMPLING LOCKED"] and rows[-1] == "ok", rows)
		count, diff = (160, 4) if f else (0, 50)
		check(rows[2] == f"WINDOWS 160 SINGLE {count} MAXUS 250 D10 {diff} GUARD OK", rows)
		check(not b.watch and not b.authorized and not b.enabled and not b.heat and not b.directions)
		check(b.dry_end-b.dry_start == 5120 and 640000 <= b.dry_clock < 641000)
		b.expect("STATUS", board.LOCKS, "ok")
	print("PASS two locked captures, 5120 conversions each, all 160 noisy first pairs rejected by DEV-07 rule", flush=True)


def success(raw, names):
	b = fixture(raw, names, timer=True)
	check(b.send() == ["CHECKING LOCKED", "DONE TIMER 0 LOCKED RESET"])
	check(b.watch == WATCHDOG and b.reset_pending and not b.edges and not b.enabled and not b.heat)
	b = fixture(raw, names, "noise")
	rows = b.send()
	check(rows[:3] == ["CHECKING LOCKED", "SAMPLING LOCKED", "WAIT PANEL"] and rows[5:6] == ["START"], rows)
	check(rows[-1] == "DONE STEPS 160 LOCKED RESET" and "WINDOWS 160 SINGLE 160 " in rows[-2], rows)
	check(rows[-2].endswith(" D10 4 GUARD OK") and 640000 <= b.clock-b.start_time < 660000, rows)
	check(b.watch == WATCHDOG and b.reset_pending and b.cleared and len(b.edges) == 640 and not b.heat)
	check(all(3000 <= y-x <= 5000 for x, y in zip(b.starts, b.starts[1:])))
	check(b.adc_reads == [b.active_start+32*i for i in range(1, 161)])
	check(b.sensors.samples[-5120:] == [11, 10]*2560)
	print("PASS locked scan, panel hold and release, watchdog, 160 modeled pulses with 16 fresh pairs each", flush=True)


def single_pair(raw, names):
	# A cold block seen by ADC? contained 3976. Supply that single
	# value before the first pulse on the original DEV-07 model.
	class Outlier(previous.Direction):
		def write(self, u, access, addr, width, value, context):
			super().write(u, access, addr, width, value, context)
			if addr == USART+4 and value == 10 and self.tx.endswith(b"START\r\n"):
				self.sensors.glitches[len(self.sensors.samples)+1] = 3976

	with patch.object(previous, "Direction", Outlier):
		b = previous.fixture(raw, names)
	check(b.send()[-1] == "ABORT STEPS 0 LOCKED RESET")
	check(b.watch == WATCHDOG and b.reset_pending and b.enabled and not b.edges and not b.heat)
	print("PASS DEV-07 single outlier reproduces a zero-step abort with modeled inputs", flush=True)


def faults(raw, names):
	# Retain the complete preflight including timeout, startup, SD and
	# clearance checks. No GPIO request may follow an invalid capture.
	with patch.object(previous, "Direction", Window), patch.object(previous, "IDENTITY", IDENTITY):
		previous.refusals(raw, names)
	reads = (((1, 0), "ADC RAIL"), ((32, 4095), "ADC RAIL"), ((5119, 3846), "ADC HOT"),
		((5120, 4013), "ADC COLD"), ("dry cold", "ADC WINDOW"), ("dry difference", "ADC DIFFERENCE"),
		("dry timeout", "ADC TIMEOUT"), ("dry switch", "INPUT"), ("dry time", "SAMPLE TIME"),
		("dry link", "SERIAL"))
	for f, reason in reads:
		b = fixture(raw, names, f)
		rows = b.send()
		check(rows[-1] == "Error:Bench blocked "+reason, f, rows)
		check(rows[-2].endswith(" GUARD "+reason), f, rows)
		check(not b.watch and not b.heat and not b.enabled and not b.edges and not b.pressed)
		check(not b.cleared and not b.authorized and not b.directions)
	print("PASS", len(reads), "capture stops before panel authorization and driver setup", flush=True)
	for i, value in ((1, 3847), (2, 4012)):
		b = fixture(raw, names, (i, value))
		rows = b.command("BENCH SENSE")
		check(rows[-1] == "ok" and rows[2].startswith("WINDOWS 160 SINGLE 1 "), rows)
		check(not b.directions and not b.watch and not b.heat)
	cases = (("lost", "LINK"), ("stop", "LINK"), ("switch", "INPUT"), ("probe", "INPUT"),
		("touch", "PANEL"), ("rail", "ADC RAIL"), ("warm", "ADC HOT"), ("difference", "ADC DIFFERENCE"),
		("high", "STEP HIGH"), ("low", "STEP LOW"), ("late", "DEADLINE"), ("first rail", "ADC RAIL"),
		("active timeout", "ADC TIMEOUT"), ("last hot", "ADC HOT"))
	for fault, reason in cases:
		b = fixture(raw, names, fault)
		rows = b.send()
		check(rows[-2].endswith(" GUARD "+reason), fault, rows)
		check(rows[-1] == f"ABORT STEPS {len(b.edges)//4} LOCKED RESET", fault, rows)
		check(b.reset_pending and b.watch == WATCHDOG and not b.heat and b.cleared)
		check(len(b.edges) < 640 and not len(b.edges)%4 and b.clock-b.start_time < 660000)
		if fault in ("first rail", "active timeout", "last hot", "high", "low"):
			check(len(b.starts) == {"first rail": 0, "active timeout": 1, "last hot": 159,
				"high": 5, "low": 4}[fault])
		else:
			check(b.starts and b.clock-b.start_time < 250000)
	print("PASS", len(cases), "active stops with guard names, including first and last ADC faults", flush=True)


def verify(raw, slots, names, *, common=True):
	with patch.object(previous, "Descent", Sensing):
		previous.serial_sampling(raw, names)
		previous.coexistence(raw, names, sensing=True)
	locked(raw, names)
	success(raw, names)
	faults(raw, names)
	if common:
		with patch.object(dev, "IDENTITY", IDENTITY), patch.object(dev, "NEXT", SENSING):
			dev.verify(raw, slots, names)


if __name__ == "__main__":
	check(len(sys.argv) == 1)
	verify(*images(True, revision=8))
