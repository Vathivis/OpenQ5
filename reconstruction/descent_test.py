# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Exercise DEV-07 with modeled pins, switches, sensors and serial input only."""
import sys
from unittest.mock import patch

import development_test as dev
from diagnostic_f103 import check
from diagnostic_gpio import B, E, RCC
from firmware_bench_test import Bench, WATCHDOG
from firmware_f103 import DESCENT, images
import firmware_test as board

IDENTITY = "FIRMWARE_NAME:OpenQ5 F103 DEV-07"


class Descent(dev.Development):
	def boot(self, name="A"):
		with patch.object(dev, "IDENTITY", IDENTITY), patch.object(dev, "NEXT", DESCENT):
			return super().boot(name)


class Direction(Bench):
	step_limit = 160
	tests = {"LOWER": "DESCEND", "TIMER": "WATCH"}
	output = DESCENT

	def __init__(self, *args, **kwargs):
		self.starts, self.adc_reads = [], []
		self.cleared = False
		super().__init__(*args, **kwargs)

	def read(self, u, access, addr, width, value, context):
		if addr == RCC+0x24 and self.cleared:
			self.put(addr, 1 << 29 if self.fault == "reset stuck" else 0, 4)
		super().read(u, access, addr, width, value, context)
		if self.enabled and self.window and len(self.edges) >= 16:
			if self.fault == "high" and addr == B+8 and len(self.edges)%4 == 2:
				self.put(addr, self.get(addr) & ~32, 4)
			if self.fault == "low" and addr == E+8 and len(self.edges)%4 == 0:
				self.put(addr, self.get(addr) | 1, 4)

	def write(self, u, access, addr, width, value, context):
		if addr == RCC+0x24 and self.which == "LOWER":
			check(value == (1 << 24 | 1 << 29) and not self.cleared and not self.watch)
			check(self.pressed and self.released and not self.enabled)
			self.cleared = True
			return
		if self.window and addr == E+16 and value == 9:
			self.starts.append(self.clock-self.start_time)
			self.adc_reads.append(len(self.sensors.samples))
		super().write(u, access, addr, width, value, context)

	def time_step(self):
		super().time_step()
		if self.phase == "run" and self.clock-self.start_time > 80000:
			if self.fault == "warm":
				self.sensors.inputs[10] = 3760
			if self.fault == "difference":
				self.sensors.inputs[10] = 3951
			if self.fault == "late":
				self.clock += 1500


def fixture(raw, names, fault=None, *, timer=False, lcd=0x8552):
	with patch.object(board, "IDENTITY", IDENTITY):
		b = Direction(raw, names, "TIMER" if timer else "LOWER", fault, lcd).boot()
	if not timer and fault != "no flag":
		b.put(RCC+0x24, 1 << 29, 4)
	root, _ = board.profile(b, b"grid=13\nrim=89\n", jobs=0)
	if fault == "update":
		b.card.sectors[root][96:107] = b"ROBIN_~1BIN"
	if fault == "profile":
		b.bus.bytes[0x6a4] = 1
	if fault == "sensor":
		b.sensors.inputs[11] = 0
	return b


def success(raw, names):
	b = fixture(raw, names, timer=True)
	check(b.send() == ["CHECKING LOCKED", "DONE TIMER 0 LOCKED RESET"])
	check(b.watch == WATCHDOG and b.reset_pending and not b.edges and not b.enabled and not b.heat)
	b = fixture(raw, names)
	for command in ("TIMER", "LOWER", "NOZZLE", "BED", "DESCEND 1", "DESCEND Z", "WATCH 1"):
		b.expect("BENCH "+command, "Error:Command disabled")
	check(not b.watch and not b.enabled)
	rows = b.send()
	check(rows[:2] == ["CHECKING LOCKED", "WAIT PANEL"] and rows[4] == "START", rows)
	check(rows[-1] == "DONE STEPS 160 LOCKED RESET", rows, len(b.edges), b.clock-b.start_time)
	check(b.watch == WATCHDOG and b.reset_pending and b.cleared and len(b.edges) == 640 and not b.heat)
	check(640000 <= b.clock-b.start_time < 660000)
	check(all(3000 <= y-x <= 5000 for x, y in zip(b.starts, b.starts[1:])))
	check(all(y-x == 2 for x, y in zip(b.adc_reads, b.adc_reads[1:])))
	check(b.sensors.samples[-320:] == [11, 10]*160)
	print("PASS local hold, release, locked reset and 160 synchronized step requests with fresh sensor pairs",
		flush=True)


def refusals(raw, names):
	for fault, reason in (("no link", "CANCELLED"), ("cancel", "CANCELLED"), ("stale", "CANCELLED"),
			("tap", "CANCELLED"), ("timeout", "CANCELLED"), ("profile", "WIRING"), ("sensor", "SENSOR"),
			("update", "CHECK SD BEFORE RESET"), ("pin", "PIN OR DEBUG"),
			("no flag", "WATCHDOG CHECK"), ("reset stuck", "RESET FLAGS")):
		b = fixture(raw, names, fault)
		rows = b.send()
		check(rows[-1] == "Error:Bench blocked "+reason, fault, rows)
		check(not b.watch and not b.enabled and not b.heat)
		if reason == "CANCELLED":
			check(b.command("STATUS")[0].startswith("STOPPED "))
	for f in ("watchdog", "direction"):
		b = fixture(raw, names, f)
		check(b.send()[-1] == "ABORT STEPS 0 LOCKED RESET")
		check(not b.enabled and not b.heat and not b.edges)
	b = fixture(raw, names, lcd=0x9341)
	check(b.send()[-1] == "Error:Bench blocked BOARD" and not b.watch)
	for mask in (1, 2, 4, 8):
		b = fixture(raw, names)
		b.contacts = mask
		check(b.send()[-1] == "Error:Bench blocked SWITCH OR PROBE" and not b.watch)
	print("PASS 18 startup, panel, switch, SD, watchdog and direction refusals", flush=True)


def faults(raw, names):
	refusals(raw, names)
	aborts = ("lost", "stop", "switch", "probe", "touch", "rail", "warm", "difference", "high", "low", "late")
	for fault in aborts:
		b = fixture(raw, names, fault)
		rows = b.send()
		check(rows[-1] == f"ABORT STEPS {len(b.edges)//4} LOCKED RESET", fault, rows)
		check(b.reset_pending and b.watch == WATCHDOG and b.clock-b.start_time < 250000)
		check(not b.heat and 0 < len(b.edges) < 640 and not len(b.edges)%4)
		if fault in ("high", "low"):
			check(len(b.starts) == (5 if fault == "high" else 4))
	print("PASS", len(aborts), "active stops including readback on both step levels", flush=True)


def serial_sampling(raw, names, *, previous=False):
	# A sequence of partial reads straddles the 95 ms sampling point.
	# Each gap is short enough for the line parser to retain the request.
	def advance(b, until):
		while b.running and b.elapsed_timer < until:
			b.fire()

	model = dev.Development if previous else Descent
	b = model(raw, names).boot()
	b.schedule("ARC")
	for end, part in ((91000, b"TIM"), (104000, b"ING"), (117000, b"?")):
		advance(b, end)
		check(b.running and not b.transact(part))
	advance(b, 127000)
	b.transact(b"\n")
	view = dev.timing(b.command("TIMING?")[:-1])
	if previous:
		check(not b.running and view.fault == 4 and view.status == "INTERRUPT", view)
		b.closed()
		print("PASS reproduced DEV-06 stale sample across a partial status request", flush=True)
		return
	check(b.running and view.fault == 0 and view.samples == 4, view)
	check(b.command("TIMING AGE?")[0].endswith("READ US 0 DURING IO 1"))
	b.expect("TIMING CANCEL", "ok")
	b.closed()

	# Advance the real timer inside the UART reply. Keep the four sent
	# lines consistent even if the ADC finishes during transmission.
	for line in (1, 2, 3):
		b = Descent(raw, names).boot()
		b.schedule("ARC")
		advance(b, 90500)
		before = b.interrupts
		report = dev.timing(dev.interrupted_report(b, line, 12))
		check(report.events == before and report.samples == 3 and not report.fault, report)
		newer = dev.timing(b.command("TIMING?")[:-1])
		check(newer.samples == 4 and newer.events == before+12 and b.running, newer)
		b.expect("TIMING AGE?", f"SAMPLE GAP US {b.elapsed_timer+8} READ US 0 DURING IO 1", "ok")
		b.expect("TIMING CANCEL", "ok")
		b.closed()

	b = Descent(raw, names).boot()
	b.schedule("ARC")
	advance(b, 90500)
	b.sensors.inputs[10] = 4095
	dev.interrupted_report(b, 2, 12)
	b.closed()
	check(b.command("TIMING?")[0] == "TIMING ONLY ARC / SENSOR")
	print("PASS sensors during partial requests and three reply boundaries, coherent counters and ADC stop", flush=True)


def coexistence(raw, names, *, sensing=False, motion="DESCEND"):
	requests = ("BENCH "+motion, "BENCH WATCH")+(("BENCH SENSE",) if sensing else ())
	b = Descent(raw, names, 0x8552).boot()
	b.expect("SIM DEMO", "SIM ONLY QUEUED", "ok")
	for command in requests:
		b.expect(command, "Error:Simulation busy")
	b.expect("SIM PAUSE", "ok")
	for command in requests:
		b.expect(command, "Error:Simulation busy")
	b.expect("SIM CANCEL", "ok")
	b.schedule("FAST")
	for command in requests:
		b.expect(command, "Error:Timing busy")
	b.expect("TIMING CANCEL", "ok")
	b.closed()
	b.expect("M112", "Error:Stopped. Outputs locked.")
	for command in requests:
		b.expect(command, "Error:Stopped. Reset required.")
	check(not b.card.starts and not b.erase and not b.program)
	b.guard.check_idle()
	print("PASS no physical request during simulation, pause, timer activity or stop", flush=True)


def verify(raw, slots, names, *, common=True):
	serial_sampling(raw, names)
	coexistence(raw, names)
	success(raw, names)
	faults(raw, names)
	if common:
		with patch.object(dev, "IDENTITY", IDENTITY), patch.object(dev, "NEXT", DESCENT):
			dev.verify(raw, slots, names)


if __name__ == "__main__":
	check(len(sys.argv) == 1)
	verify(*images(True, revision=7))
