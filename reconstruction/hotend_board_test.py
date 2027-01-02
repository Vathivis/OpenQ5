# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Exercise the hotend and fan through linked ARM with modeled UART, ADC and GPIO."""
from contextlib import nullcontext
from itertools import pairwise
from pathlib import Path
import re
from unittest.mock import patch

from unicorn import UC_HOOK_CODE, arm_const as arm

import clock72_board_test as clock72
import dma_board_test as dma
import fast_board_test as fast
import firmware_f103
import diagnostic_panel
from diagnostic_f103 import check
from diagnostic_gpio import A, B, C, E, OUTPUTS, RCC, Guard
from diagnostic_test import USART, VTOR
from firmware_bench_test import CANCEL, KEY, WATCHDOG
from live_temperature_test import FastPanel, LiveFields, direct_heat_input
from usb_f103 import unpack_slot


FAN, HEATER = (B, 1, 0), (C, 3, 0)
RUN_OUTPUT = {"FANCHECK": FAN, "HOTEND": HEATER}
WATCHDOG_MIN_US = 3200*16*1_000_000//60_000
POLL_US = 4000
NOZ = re.compile(r"NOZ MS:(\d+) T:(-?\d+) B:(-?\d+) ST:(\d+) PWM:(\d+) FAN:([01])")
NOZZLE = re.compile(r"NOZZLE MS:(\d+) BASE:(-?\d+) T:(-?\d+) B:(-?\d+) PEAK:(-?\d+)"
	r" ON:(\d+) FAN:(\d+) HOLD:(\d+) OFF:(\d+) MIN:(-?\d+) MAX:(-?\d+) SUM:(-?\d+) N:(\d+) GAP:(\d+) CUT:(\d+)")


class HotendGuard(dma.DmaGuard):
	def companions_held(self, output):
		return all(self.held(pin) for pin in (*OUTPUTS, FAN) if pin != output)

	def outputs_match(self):
		for port, pin, off in (*OUTPUTS, FAN):
			level = self.board.requested.get((port, pin, off), off)
			if not self.held((port, pin, int(level))):
				return False
		return True

	def locked_outputs(self):
		check(self.remapped and all(self.held(pin) for pin in OUTPUTS), "Heaters or motors not locked")
		b = self.board
		check(not b.get(B+12) & 2 and (not b.fan_configured or self.held(FAN)), "Fan not locked")

	def checked_activation(self, output):
		b = self.board
		check(output == RUN_OUTPUT.get(b.mode) and b.stop_at is None, "Wrong actuator enabled", b.mode, output)
		check(b.authorized and b.pressed and b.released and b.cleared and b.watch == WATCHDOG,
			"Output enabled before local approval and watchdog", output)
		check(b.fast and b.get(clock72.CFGR) == clock72.FAST_CFGR and not b.dma.gated,
			"Output enabled outside the validated clock and ADC window", output)
		check(b.dry_end-b.dry_start == 160*32 and len(b.dma.records) >= 320,
			"Output enabled before the locked scans finish", len(b.dma.records))
		check(self.companions_held(output), "Companion output active", output)
		port, pin, _ = output
		check(self.held((port, pin, int(b.requested[output]))), "Unexpected output mode or latch", output)
		if output == HEATER:
			# Q5Hotend begins with Q5Thermal, whose third 32-bit field
			# counts accepted pairs. Observe it independently of IWDG writes.
			check(b.controller and b.get(b.controller+8) >= 3, "Heater enabled before three accepted pairs")

	def write(self, addr, value):
		b = self.board
		if A <= addr <= E+16:
			for output in (FAN, HEATER):
				port, pin, _ = output
				if addr == port+16 and value & (1 << pin):
					check(not value & (1 << (pin+16)), "Conflicting actuator BSRR bits", output)
					self.checked_activation(output)
					value &= ~(1 << pin)
				if addr == B and output == FAN:
					mode = value >> 4 & 15
					if mode != b.get(B) >> 4 & 15:
						check(mode == 2 and b.authorized and b.watch == WATCHDOG and b.fast
							and len(b.dma.records) == 320 and not b.get(B+12) & 2,
							"Unsafe fan mode change", mode)
						b.fan_configured = True
			# Keep the ordinary GPIO restrictions on every other bit,
			# including a second output in the same BSRR write.
			return Guard.write(self, addr, value)
		super().write(addr, value)


class Board(clock72.ButtonBoard):
	release_id = "dev-26"
	mode = None
	live_feed = False

	@property
	def uses_live_panel(self):
		return self.release_id in ("dev-28", "dev-29")

	def __init__(self, *args, **kwargs):
		panel = patch.object(diagnostic_panel, "Panel", FastPanel) if self.uses_live_panel else nullcontext()
		with panel:
			super().__init__(*args, **kwargs)
		self.guard = HotendGuard(self)
		self.requested = {FAN: False, HEATER: False}
		self.fan_configured = False
		self.actuator_edges = []
		self.watch_start = self.injected_at = self.stop_at = None
		self.locked_reports = 0
		self.row_started_locked = False
		self.controller = self.last_tick = None
		self.fault_release = None
		self.live_fields = None

	def observe(self, slot):
		super().observe(slot)
		elf_path = self.output/(slot+".elf")
		_, symbols = unpack_slot(elf_path.read_bytes(), slot)
		stop = symbols["q5_stop"] & ~1
		self.u.hook_add(UC_HOOK_CODE, self.observe_stop, begin=stop, end=stop)
		tick = symbols["q5_hotend_tick"] & ~1
		self.u.hook_add(UC_HOOK_CODE, self.observe_tick, begin=tick, end=tick)
		self.fault_release = symbols["diag_release_io"] & ~1
		if self.uses_live_panel:
			self.live_fields = LiveFields(self, symbols, elf_path, feed=self.live_feed)

	def observe_tick(self, u, pc, width, context):
		state = u.reg_read(arm.UC_ARM_REG_R0)
		if self.controller is not None:
			check(state == self.controller and POLL_US <= self.clock-self.last_tick < POLL_US+500,
				"Wrong actuator controller window cadence", self.clock-self.last_tick)
		self.controller, self.last_tick = state, self.clock
		if self.fault == "full trace":
			# Only the ADC input is synthetic. Advance through both plateaus
			# and cooling without modifying the firmware's state or clock.
			if not hasattr(self, "trace_start"):
				self.trace_start = self.clock
				self.cool_start = None
			ms = (self.clock-self.trace_start)//1000
			if self.get(state+160) == 5:
				if self.cool_start is None:
					self.cool_start = self.clock
				value = 336+min(200, (self.clock-self.cool_start)//100000)
			elif self.uses_live_panel:
				value = direct_heat_input(ms, warm=True)
			elif ms < 14000:
				value = 3936-min(508, max(0, ms-600)*508//7000)
			else:
				value = 3428-min(3092, (ms-14000)*3092//32000)
			self.sensors.inputs[11] = value
			if self.uses_live_panel and ms >= 8000:
				self.sensors.inputs[10] = 3932

	def observe_stop(self, u, pc, width, context):
		if self.watch:
			check(not any(self.requested.values()) and not self.dma.gated, "Stop entered with active output or DMA")
			self.guard.locked_outputs()
			if self.live_fields:
				self.live_fields.stop_prompt()
			self.stop_at = self.clock

	def fast_time(self):
		previous_ping = self.ping
		super().fast_time()
		if self.uses_live_panel and self.fault == "full trace" and self.last_tick is not None and not self.dma.gated:
			# Retain the ADC and end of each period at full resolution.
			elapsed = self.clock-self.last_tick
			if 250 <= elapsed < 3400:
				self.advance_us(min(375, 3400-elapsed))
		if not self.actuator_edges:
			return
		elapsed = self.clock-self.actuator_edges[0][0]
		if self.fault == "fault vector" and elapsed >= 8000 and any(self.requested.values()):
			self.u.emu_stop()
			return
		if self.fault == "modulation":
			# Feed a small thermal rise into the real DMA conversions.
			self.sensors.inputs[11] = 3936-min(100, 4*(elapsed//40_000))
			if elapsed < 1_100_000 or not self.requested[HEATER] or self.injected_at is not None:
				return
			self.rx.append((ord("M"), 0))
			self.injected_at = self.clock
		if self.fault == "link" and (self.injected_at is not None or any(self.requested.values())):
			if self.ping != previous_ping:
				check(self.rx.pop() == (ord("."), 0))
				if self.injected_at is None:
					self.injected_at = self.clock
		fault_delay = 450_000 if self.fault == "live touch" else 8_000
		if elapsed < fault_delay or not any(self.requested.values()) or self.injected_at is not None:
			return
		if self.fault in ("touch", "live touch"):
			self.sensors.touch[0xd0], self.sensors.touch[0x90] = CANCEL
		elif self.fault == "ADC rail":
			self.sensors.inputs[11] = 4095
		elif self.fault == "DMA transfer":
			if self.dma.gated:
				return
			self.dma.inject("transfer second", window=len(self.dma.records))
		else:
			return
		self.injected_at = self.clock

	def read(self, u, access, addr, width, value, context):
		super().read(u, access, addr, width, value, context)
		output = RUN_OUTPUT.get(self.mode)
		if self.fault == "wrong output" and output and self.requested[output]:
			port, pin, _ = output
			if addr == port+8:
				check(self.get(port+12) & (1 << pin), "Readback fault requires a high latch")
				self.put(addr, self.get(addr) & ~(1 << pin), 4)
				if self.injected_at is None:
					self.injected_at = self.clock

	def write(self, u, access, addr, width, value, context):
		if addr == KEY and self.watch == WATCHDOG:
			check(width == 4 and value == 0xaaaa and self.fast and self.authorized and not self.dma.gated)
			check(self.stop_at is None and not self.enabled and not self.edges)
			previous = self.refresh[-1] if self.refresh else self.watch_start
			check(0 < self.clock-previous < WATCHDOG_MIN_US, "Watchdog refresh after minimum timeout")
			if self.refresh:
				check(99_000 <= self.clock-previous <= 126_000, "Refresh outside accepted sample cadence")
			check(self.guard.outputs_match(), "Watchdog refresh with wrong output")
			self.refresh.append(self.clock)
			return
		if addr == USART+4:
			if not self.tx or self.tx[-1] == 10:
				self.row_started_locked = self.stop_at is not None
			if self.stop_at is not None:
				self.guard.locked_outputs()
				check(not self.dma.gated and not self.window, "Transmitted final report before shutdown")
		super().write(u, access, addr, width, value, context)
		if addr == USART+4 and value == 10:
			row = bytes(self.tx).splitlines()[-1]
			if self.watch and row.startswith((b"NOZZLE ", b"WINDOWS ", b"DONE ", b"ABORT ")):
				check(self.row_started_locked, "Final report started before shutdown", row)
				self.locked_reports += 1
		if addr == KEY and value == 0xcccc:
			self.watch_start = self.clock
		for output in (FAN, HEATER):
			port, pin, _ = output
			if addr == port+16 and value & (0x10001 << pin):
				on = bool(value & (1 << pin))
				check(bool(self.get(port+12) & (1 << pin)) == on, "GPIO model failed to apply BSRR")
				if self.requested[output] != on:
					self.actuator_edges.append((self.clock, output, on))
					self.requested[output] = on


def fixture(image, slot, mode, fault="normal"):
	b = fast.fixture(image, slot, "LOWER", fault)
	b.mode = mode
	b.tests = {"LOWER": mode}
	return b


def locked(b):
	check(not b.enabled and not b.directions and not b.edges and not b.groups)
	check(not b.erase and not b.program and b.locked and not b.keys)
	check(not any(b.requested.values()))
	b.guard.locked_outputs()
	b.dma_idle()


def preflight(image, slot):
	b = fixture(image, slot, "HOTEND")
	for command in ("M104 S60", "M109 S215", "M140 S65", "M106 S255", "M107", "M42 P1 S255", "G28", "G29",
			"BENCH HOTEND 60", "BENCH FANCHECK 8"):
		b.expect(command, "Error:Command disabled")
	b.sensors.inputs[11] = 4050 if b.uses_live_panel else 3600
	check(b.send() == ["CHECKING LOCKED", "Error:Bench blocked SENSOR"])
	check(not b.watch and not b.actuator_edges and not b.authorized and not b.fast)
	locked(b)
	b = fixture(image, slot, "FANCHECK")
	if b.uses_live_panel:
		b.sensors.inputs[11] = 450
		check(b.send() == ["CHECKING LOCKED", "Error:Bench blocked SENSOR"], "Fan check accepted a warm nozzle")
		b.sensors.inputs[11] = 3936
	b.put(RCC+0x24, 0, 4)
	check(b.send() == ["CHECKING LOCKED", "Error:Bench blocked WATCHDOG CHECK"])
	check(not b.watch and not b.actuator_edges and not b.authorized and not b.fast)
	locked(b)
	for mode, fault, reason in (("HOTEND", "cancel", "PANEL CANCEL"), ("FANCHECK", "no link", "PANEL LINK")):
		b = fixture(image, slot, mode, fault)
		rows = b.send(budget=170_000_000)
		check(rows == ["CHECKING LOCKED", "SAMPLING LOCKED", "WAIT PANEL", "Error:Bench blocked "+reason], rows)
		check(not b.watch and not b.actuator_edges and not b.authorized and not b.fast)
		locked(b)
	print("PASS", slot, "heater and fan preflight, panel refusals and disabled ordinary commands", flush=True)


def run(b, reason):
	before = bytes(b.bus.bytes)
	rows = b.send(budget=1_800_000_000 if b.fault == "full trace" else 260_000_000)
	check(rows[:3] == ["CHECKING LOCKED", "SAMPLING LOCKED", "WAIT PANEL"] and rows[5] == "START", rows)
	check(b.authorized and b.watch == WATCHDOG and b.reset_pending and not b.window, rows)
	check(b.stop_at is not None and b.locked_reports, rows)
	status = "DONE" if reason == "OK" else "ABORT"
	check(rows[-1] == f"{status} GROUPS 0 LOCKED RESET", rows)
	check(rows[-2].startswith("WINDOWS ") and rows[-2].endswith(" GUARD "+reason), rows)
	check(NOZZLE.fullmatch(rows[-3]), rows)
	check(bytes(b.bus.bytes) == before)
	locked(b)
	return rows


def fan_only(image, slot):
	b = fixture(image, slot, "FANCHECK")
	rows = run(b, "OK")
	check([(pin, on) for _, pin, on in b.actuator_edges] == [(FAN, True), (FAN, False)], b.actuator_edges)
	(on, _, _), (off, _, _) = b.actuator_edges
	check(8_000_000-POLL_US < off-on <= 8_125_000, b.actuator_edges)
	check(off <= b.stop_at and b.refresh, rows)
	summary = NOZZLE.fullmatch(rows[-3])
	check(int(summary[6]) == int(summary[15]) == 0 and abs(1000*int(summary[7])-(off-on)) < 1000, rows)
	progress = [NOZ.fullmatch(row) for row in rows if row.startswith("NOZ ")]
	check(progress and all(m and m.group(4, 5, 6) == ("1", "0", "1") for m in progress), rows)
	times = [int(m[1]) for m in progress]
	check(7 <= len(times) <= 8 and all(1000 <= y-x <= 1125 for x, y in pairwise(times)), times)
	if b.live_fields:
		b.live_fields.complete(fan=True)
	print("PASS", slot, "eight-second fan-only cycle and shutdown before report", flush=True)


def complete_nozzle(image, slot):
	from hotend_client_test import Bench

	b = fixture(image, slot, "HOTEND", "full trace")
	direct = b.uses_live_panel
	if direct:
		b.sensors.inputs[11] = 450
		b.expect("BENCH?", "CHECKING LOCKED", "INPUTS OPEN SETTINGS OK SD OK", "ok")
	rows = run(b, "OK")
	progress = [NOZ.fullmatch(row) for row in rows[6:-3]]
	check(all(progress) and {m[4] for m in progress} == ({"3", "4", "5"} if direct else {"2", "3", "4", "5"}), rows)
	check(b.cool_start and b.actuator_edges and not b.actuator_edges[-1][2])
	check(all(pin == HEATER for _, pin, _ in b.actuator_edges))
	check(b.actuator_edges[-1][0] <= b.cool_start and b.stop_at-b.cool_start >= 19_990_000)
	high = 0
	for (start, _, on), (stop, _, off) in zip(b.actuator_edges[::2], b.actuator_edges[1::2], strict=True):
		check(on and not off and 0 < stop-start <= 75_000)
		high += stop-start
	summary = NOZZLE.fullmatch(rows[-3])
	check(abs(high-1000*int(summary[6])) < 1000*len(b.actuator_edges)//2 and high > 0)
	check(int(summary[15])-int(summary[3]) >= 50, rows[-3])
	if b.live_fields:
		b.live_fields.complete()
	if direct:
		from bench_client import WARM_SUCCESS

		check(1950 <= int(summary[2]) <= 2000 and min(int(m[2]) for m in progress) < int(summary[2]), rows[-3])
		wire = Bench("hotend", rows, release=b.release_id, before=(int(summary[2])/10, int(progress[0][3])/10),
			preflight=WARM_SUCCESS)
	else:
		wire = Bench("hotend", rows)
	wire.run()
	check(wire.resets == 1 and wire.reports[-2] == rows[-1], wire.reports)
	heating = "warm direct start" if direct else "60 C stage"
	print("PASS", slot, heating, "215 C hold, power off and cooldown through PC parser", rows[-3], flush=True)


def active_fault(image, slot, mode, fault, reason):
	b = fixture(image, slot, mode, fault)
	rows = run(b, reason)
	check(b.actuator_edges and b.injected_at is not None, fault, rows)
	output = RUN_OUTPUT[mode]
	check(all(pin == output for _, pin, _ in b.actuator_edges), fault, b.actuator_edges)
	on, _, first_high = b.actuator_edges[0]
	off, _, last_high = b.actuator_edges[-1]
	check(first_high and not last_high and on <= b.injected_at <= off <= b.stop_at, fault, b.actuator_edges)
	limit = 550_000 if fault == "link" else 2*POLL_US
	check(off-b.injected_at <= limit, fault, off-b.injected_at)
	if fault == "modulation":
		check(len(b.actuator_edges) >= 8, rows, b.actuator_edges)
		stage, minimum, maximum = ("3", 69_000, 77_000) if b.uses_live_panel else ("2", 44_000, 50_000)
		for i in range(0, 6, 2):
			(rise, _, high), (fall, _, low), (next_rise, _, _) = b.actuator_edges[i:i+3]
			check(high and not low and minimum <= fall-rise <= maximum, b.actuator_edges[:8])
			check(99_000 <= next_rise-rise <= 126_000, b.actuator_edges[:8])
		check(any(m and m[4] == stage and m[5] != "0" and m[6] == "0"
			for m in map(NOZ.fullmatch, rows)), rows)
	if fault == "DMA transfer":
		check(b.dma.injected == 1, rows)
	if fault == "live touch":
		phase = "FAN TEST" if mode == "FANCHECK" else "HEATING"
		check(phase in b.live_fields.frames, "Touch stop did not exercise a completed live field", mode)
	print("PASS", slot, mode, fault, "locks before report", flush=True)


def wrong_display_timing(image, slot):
	b = fixture(image, slot, "HOTEND", "lcd timing readback")
	run(b, "LCD TIMING")
	check(b.panel.fast_timing and b.panel.timing_readback_failed and b.controller is None
		and not b.actuator_edges and not b.fan_configured, "Failed LCD timing readback allowed an actuator")
	print("PASS", slot, "LCD timing readback failure stops before heater and fan setup", flush=True)


def fault_vector(image, slot, mode):
	b = fixture(image, slot, mode, "fault vector")
	u = b.u
	b.tx.clear()
	b.rx.extend((byte, 0) for byte in f"BENCH {mode}\n".encode("ascii"))
	u.emu_start(u.reg_read(arm.UC_ARM_REG_PC) | 1, 0, count=170_000_000)
	output = RUN_OUTPUT[mode]
	check(b.requested[output] and not b.stop_at and not b.dma.gated, "No active actuator at fault entry", mode)
	check(b.guard.outputs_match() and b.authorized and b.watch == WATCHDOG)
	before = bytes(b.tx)
	reached_release = False

	def release(u, pc, width, context):
		nonlocal reached_release
		b.guard.locked_outputs()
		reached_release = True
		u.emu_stop()

	u.hook_add(UC_HOOK_CODE, release, begin=b.fault_release, end=b.fault_release)
	# Dispatch the slot's real HardFault vector. NVIC exception timing
	# and stacking are outside the GPIO model.
	u.reg_write(arm.UC_ARM_REG_XPSR, (1 << 24) | 3)
	u.emu_start(b.get(b.get(VTOR)+12), 0, count=20_000)
	check(reached_release and bytes(b.tx) == before and not b.window, "Fault did not silently lock first", mode)
	check(u.reg_read(arm.UC_ARM_REG_PRIMASK) == 1 and not b.reset_pending)
	locked(b)
	print("PASS", slot, mode, "HardFault vector locks before peripheral release", flush=True)


def verify(image, *, directory=None, slot=None, revision=26):
	"""Check either linked slot or both by default. No build is started here."""
	directory = Path(directory) if directory is not None else firmware_f103.TARGETS[revision][0]
	slots = (slot,) if slot is not None else ("A", "B")
	identity = f"FIRMWARE_NAME:OpenQ5 F103 DEV-{revision}"
	with clock72.watchdog_schedule(revision), patch.object(Board, "output", directory), \
			patch.object(Board, "release_id", f"dev-{revision}"), patch.object(fast, "Fast", Board), \
			patch.object(fast, "IDENTITY", identity):
		for name in slots:
			preflight(image, name)
			fan_only(image, name)
			for fault, reason in (("touch", "PANEL"), ("link", "LINK"), ("ADC rail", "ADC RAIL"),
					("DMA transfer", "ADC DMA"), ("wrong output", "NOZ PINS"), ("modulation", "LINK")):
				active_fault(image, name, "HOTEND", fault, reason)
			active_fault(image, name, "FANCHECK", "touch", "PANEL")
			if revision >= 28:
				wrong_display_timing(image, name)
				active_fault(image, name, "HOTEND", "live touch", "PANEL")
				active_fault(image, name, "FANCHECK", "live touch", "PANEL")
			for mode in ("FANCHECK", "HOTEND"):
				fault_vector(image, name, mode)
		complete_nozzle(image, slots[-1])


if __name__ == "__main__":
	verify(firmware_f103.images(revision=26))
