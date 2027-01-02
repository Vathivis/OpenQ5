# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Exercise supervised feeds through the linked ARM monitor and modeled GPIO."""
from ctypes import c_int32
from itertools import pairwise
from pathlib import Path
import re
from struct import pack_into
from unittest.mock import patch

from unicorn import UC_HOOK_CODE, arm_const as arm

import clock72_board_test as clock72
import fast_board_test as fast
import firmware_f103
import hotend_board_test as nozzle
from diagnostic_f103 import check
from diagnostic_gpio import B, D, OUTPUTS, field
from diagnostic_test import USART, VTOR
from firmware_bench_test import CANCEL, COUNTER, WATCHDOG
from live_temperature_test import direct_heat_input
from usb_f103 import unpack_slot


EN, STEP, DIR = (B, 3, 1), (D, 6, 0), (D, 3, 0)
MOTION = EN, STEP
COUNT = 367
FAULT_EDGE = 12
FEED_PERIOD_LIMIT_US = 4750  # 4 ms after the pulse, plus the next DMA and timer reads.
FEED = re.compile(r"FEED STEPS:(\d+) START:(\d+) END:(\d+) MIN:(\d+) MAX:(\d+)")
# Q5Hotend starts with Q5Thermal. Offsets describe the 32-bit linked ABI.
AT, CONTROL_TOOL, TARGET = 12, 16, 24
STAGE, TICKS, MS, ON = 160, 168, 176, 196
STABLE, HOLD_AT, TOOL, STATE_SIZE = 212, 216, 240, 264
HIGH, HOLD, COOL = 3, 4, 5


class FeedGuard(nozzle.HotendGuard):
	def companions_held(self, output):
		b = self.board
		return all(self.held((port, pin, b.expected_level((port, pin, off))))
			for port, pin, off in (*OUTPUTS, nozzle.FAN) if (port, pin, off) != output)

	def outputs_match(self):
		return self.companions_held(None)

	def write(self, addr, value):
		b = self.board
		if addr == D:
			_, shift = field(*DIR[:2])
			if (value ^ b.get(D)) & (15 << shift):
				b.check_feed_window()
				check(value >> shift & 15 == 2 and not b.get(D+12) & 8 and not b.enable_on,
					"E0 direction must be preloaded forward while the driver is disabled")
				value = (value & ~(15 << shift)) | (b.get(D) & (15 << shift))
		if addr == D+16 and value & (0x10001 << DIR[1]):
			b.check_feed_window()
			check(not value & (1 << DIR[1]) and not b.enable_on, "E0 direction change while enabled or reversed")
			value &= ~(0x10001 << DIR[1])
		for port, pin, off in MOTION:
			if addr != port+16:
				continue
			bits = value & (0x10001 << pin)
			if bits == ((1 << pin) if not off else (1 << (pin+16))):
				b.check_feed_window()
				check(self.held(DIR), "E0 activated with wrong direction mode or latch")
				if port == D:
					check(b.enable_on and not b.step_on and self.held((B, 3, 0)), "Unsafe E0 rising edge")
				else:
					check(not b.enable_on and not b.step_on and b.enable_start is None,
						"E0 enable outside the single feed segment")
				value &= ~bits
			elif bits and (port, pin, off) == STEP and b.enable_on:
				check(bits == 1 << (pin+16) and b.step_on, "Unexpected E0 STEP write while enabled", bits)
				value &= ~bits
		super().write(addr, value)


class Board(nozzle.Board):
	release_id = "dev-27"
	mode = "HOTEND"
	live_feed = True
	feed_mm = 1
	tests = {"LOWER": "FEED"}

	def __init__(self, *args, **kwargs):
		super().__init__(*args, **kwargs)
		self.guard = FeedGuard(self)
		self.enable_on = self.step_on = False
		self.enable_start = self.enable_end = None
		self.rises, self.falls = [], []
		self.last_feed_action = None
		self.step_timed = False
		self.last_tool = None
		self.checkpoint = self.seed = None
		self.link_at = None
		self.bad_readback = False
		self.fault_edge = 80 if self.fault == "feed live touch" else FAULT_EDGE

	@property
	def feed_steps(self):
		return COUNT*self.feed_mm

	@property
	def feed_phase(self):
		return f"FEED {self.feed_mm} MM"

	def observe(self, slot):
		super().observe(slot)
		_, symbols = unpack_slot((self.output/(slot+".elf")).read_bytes(), slot)
		start = symbols["q5_hotend_start"] & ~1
		self.u.hook_add(UC_HOOK_CODE, self.observe_start, begin=start, end=start)

	def observe_start(self, u, pc, width, context):
		if self.seed is not None:
			# Admission, approval, watchdog and locked scans still ran on ARM.
			# Supply the hot ADC input before the first window at the checkpoint.
			self.sensors.inputs[11] = 336
			state = u.reg_read(arm.UC_ARM_REG_R0)
			resume = u.reg_read(arm.UC_ARM_REG_LR) & ~1

			def restore_checkpoint(u, pc, width, context):
				# Preserve fields appended after the legacy heater state.
				u.mem_write(state, self.seed)
				self.put(state+TICKS, self.get(COUNTER), 4)
				self.put(state+ON, 0, 4)  # Keep the actual PC3 latch low.

			u.hook_add(UC_HOOK_CODE, restore_checkpoint, begin=resume, end=resume)

	def observe_tick(self, u, pc, width, context):
		state = u.reg_read(arm.UC_ARM_REG_R0)
		first = self.controller is None
		if not first:
			elapsed = self.clock-self.last_tick
			after_feed = self.last_feed_action is not None and self.last_feed_action >= self.last_tick
			limit = FEED_PERIOD_LIMIT_US if after_feed else nozzle.POLL_US+500
			check(state == self.controller and nozzle.POLL_US <= elapsed < limit,
				"Wrong feed controller cadence", elapsed, len(self.rises), self.enable_on)
		self.controller, self.last_tick = state, self.clock
		self.last_tool = c_int32(u.reg_read(arm.UC_ARM_REG_R3)).value
		if first:
			self.trace_start = self.clock
			self.cool_start = None
			if self.seed is not None:
				check(self.last_tool >= 2140, "Fault replays need a real hot DMA window", self.last_tool)
		if self.seed is not None:
			return
		ms = (self.clock-self.trace_start)//1000
		if self.get(state+STAGE) == COOL:
			if self.cool_start is None:
				self.cool_start = self.clock
			value = 336+min(200, (self.clock-self.cool_start)//100000)
		elif self.live_fields:
			value = direct_heat_input(ms)
		elif ms < 14000:
			value = 3936-min(508, max(0, ms-600)*508//7000)
		else:
			value = 3428-min(3092, (ms-14000)*3092//32000)
		self.sensors.inputs[11] = value
		if self.live_fields and ms >= 8000:
			self.sensors.inputs[10] = 3932
		if self.get(state+STAGE) == HIGH and self.get(state+STABLE) and 2140 <= self.get(state+TOOL) <= 2160:
			self.checkpoint = bytes(u.mem_read(state, STATE_SIZE))

	def expected_level(self, output):
		if output == EN:
			return not self.enable_on
		if output == STEP:
			return self.step_on
		return self.requested.get(output, output[2])

	def check_feed_window(self):
		state = self.controller
		check(self.authorized and self.pressed and self.released and self.cleared and self.watch == WATCHDOG
			and self.stop_at is None and self.fast and self.get(clock72.CFGR) == clock72.FAST_CFGR,
			"E0 changed before local approval and watchdog")
		check(state and self.get(state+STAGE) == HOLD and self.get(state+TARGET) == 2150
			and 2140 <= self.get(state+CONTROL_TOOL) <= 2160 and self.last_tool >= 1750,
			"E0 changed outside the feed temperature gate")
		if self.release_id == "dev-29":
			hold = self.get(state+HOLD_AT)
			limit = 20_000 if self.feed_mm == 10 else 2000
			check(0 <= self.get(state+MS)-hold <= limit, "E0 changed outside the allowed hold interval")
			if self.enable_start is None:
				stable = self.get(state+STABLE)
				settle = 12_000 if self.feed_mm == 10 else 5000
				check(stable and settle <= hold-stable <= settle+125,
					"E0 changed without the requested settling period", self.feed_mm, hold-stable)
		check(0 <= self.get(state+MS)-self.get(state+AT) <= 125,
			"E0 changed with a stale control temperature")
		check(not self.dma.gated and self.dma.records and self.dma.records[-1][:2] == (32, 32)
			and self.clock-self.last_tick < nozzle.POLL_US and self.heard and self.clock-self.heard < 500_000,
			"E0 changed without a fresh, accepted sensor window and link")
		check(self.guard.outputs_match() and not self.requested[nozzle.FAN], "Companion output active at feed")

	def fast_time(self):
		if self.step_on:
			# Use 1 us timer reads inside the STEP-high interval. The 25 us
			# normal model would hide any positive width below 5 us.
			if self.step_timed:
				self.advance_us(1)
			else:
				self.step_timed = True
			return
		previous_ping = self.ping
		super().fast_time()
		if self.last_tick is not None and not self.enable_on and not self.dma.gated:
			# During the locked wait between thermal windows, cover more
			# virtual time per timer read. Keep the end of each period,
			# DMA acquisition and every enabled E0 window at full resolution.
			elapsed = self.clock-self.last_tick
			if 250 <= elapsed < 3400:
				self.advance_us(min(375, 3400-elapsed))
		if self.link_at is not None and self.ping != previous_ping:
			check(self.rx.pop() == (ord("."), 0))

	def read(self, u, access, addr, width, value, context):
		super().read(u, access, addr, width, value, context)
		# Hold the physical DIR input high while leaving its programmed
		# low latch intact. The mismatch can precede enable or follow a pulse.
		if addr == D+8 and self.fault in ("feed direction start", "feed direction running"):
			before = self.fault == "feed direction start" and self.enable_start is None
			during = self.fault == "feed direction running" and self.enable_on and len(self.rises) >= FAULT_EDGE
			if (before or during) and self.guard.held(DIR):
				self.put(addr, self.get(addr) | (1 << DIR[1]), 4)
				self.bad_readback = True
		if addr == B+8 and self.fault == "feed readback" and self.enable_on and len(self.rises) >= FAULT_EDGE:
			check(not self.get(B+12) & 8, "Readback injection requires a low E0 enable latch")
			self.put(addr, self.get(addr) | 8, 4)
			self.bad_readback = True
		if addr == D+8 and self.fault == "feed last readback" and self.step_on and len(self.rises) == self.feed_steps:
			check(self.get(D+12) & (1 << STEP[1]), "Readback injection requires a high E0 STEP latch")
			self.put(addr, self.get(addr) & ~(1 << STEP[1]), 4)
			self.bad_readback = True

	def write(self, u, access, addr, width, value, context):
		if addr == USART+4 and self.stop_at is not None:
			check(not self.enable_on and not self.step_on, "Report began with E0 active")
		super().write(u, access, addr, width, value, context)
		if addr == B+16 and value & (0x10001 << EN[1]):
			active = not bool(self.get(B+12) & (1 << EN[1]))
			if active and not self.enable_on:
				self.enable_start = self.last_feed_action = self.clock
				if self.fault == "feed cold entry":
					self.sensors.inputs[11] = 800
			elif self.enable_on and not active:
				self.enable_end = self.clock
			self.enable_on = active
		if addr == D+16 and value & (0x10001 << STEP[1]):
			active = bool(self.get(D+12) & (1 << STEP[1]))
			if active and not self.step_on:
				self.step_on, self.step_timed = True, False
				self.last_feed_action = self.clock
				self.rises.append((self.clock, len(self.dma.records), self.get(self.controller+MS),
					self.get(self.controller+CONTROL_TOOL)))
				check(len(self.rises) <= self.feed_steps, "Extra E0 pulse")
				if len(self.rises) == self.fault_edge:
					self.inject_feed_fault(u)
			elif self.step_on and not active:
				self.step_on = False
				self.falls.append(self.clock)
		if addr == USART+4 and value == 10 and bytes(self.tx).splitlines()[-1].startswith(b"FEED STEPS:"):
			check(self.row_started_locked, "FEED report started before shutdown")
			self.locked_reports += 1

	def inject_feed_fault(self, u):
		if self.fault == "feed stop":
			self.rx.append((ord("M"), 0))
		elif self.fault == "feed link":
			self.link_at = self.heard
		elif self.fault in ("feed touch", "feed live touch"):
			self.sensors.touch[0xd0], self.sensors.touch[0x90] = CANCEL
		elif self.fault == "feed DMA":
			self.dma.inject("transfer second", window=len(self.dma.records))
		elif self.fault == "feed cold":
			self.sensors.inputs[11] = 800
		elif self.fault == "feed vector":
			u.emu_stop()


def fixture(image, slot, fault="feed trace", seed=None, *, action="FEED"):
	b = fast.fixture(image, slot, "LOWER", fault)
	b.bus.bytes[0x698] = 1
	pack_into("<ff", b.bus.bytes, 0x68c, 175, 275)
	b.seed = seed
	if action == "FEED10":
		b.feed_mm = 10
		b.tests = {"LOWER": action}
		if fault == "feed live touch":
			b.fault_edge = 600
	return b


def preflight(image, slot):
	b = fixture(image, slot)
	for command in ("G1 E1", "M17", "M302 S0", "BENCH FEED 1", "BENCH FEED S215"):
		b.expect(command, "Error:Command disabled")
	if b.release_id == "dev-29":
		for command in ("BENCH FEED10 10", "BENCH FEED10 S215"):
			b.expect(command, "Error:Command disabled")
	direct = bool(b.live_fields)
	for channel, invalid in ((11, 274 if direct else 3600), (11, 4050), (10, 3000 if direct else 3600), (10, 4050)):
		before = b.sensors.inputs[channel]
		b.sensors.inputs[channel] = invalid
		check(b.send() == ["CHECKING LOCKED", "Error:Bench blocked SENSOR"], channel, invalid)
		b.sensors.inputs[channel] = before
	for offset, form, bad, valid in ((200, "<f", 366, 367), (0x698, "B", 2, 1),
			(0x68c, "<f", 215, 175), (0x690, "<f", 214, 275)):
		pack_into(form, b.bus.bytes, offset, bad)
		fast.recheck(b.bus.bytes)
		check(b.send() == ["CHECKING LOCKED", "Error:Bench blocked FEED PROFILE"], offset, bad)
		pack_into(form, b.bus.bytes, offset, valid)
		fast.recheck(b.bus.bytes)
	check(not b.watch and not b.actuator_edges and not b.authorized and b.enable_start is None)
	nozzle.locked(b)
	# The motor fields are outside the version 16 checksum. A
	# disagreement in either observation must prevent panel arming.
	for address in (0x68c, 0x690, 0x698):
		b = fixture(image, slot)
		before = bytes(b.bus.bytes)
		b.bus.unstable = address
		check(b.send() == ["CHECKING LOCKED", "Error:Bench blocked EEPROM UNSTABLE"])
		check(all(b.bus.addresses[i] == 2 for i in range(0x68c, 0x699)))
		check(bytes(b.bus.bytes) == before and not b.watch and not b.authorized and not b.actuator_edges)
		nozzle.locked(b)
	b = fixture(image, slot, "cancel")
	if direct:
		b.sensors.inputs[11] = 450
	check(b.send(budget=170_000_000) == ["CHECKING LOCKED", "SAMPLING LOCKED", "WAIT PANEL",
		"Error:Bench blocked PANEL CANCEL"])
	check(not b.watch and not b.actuator_edges and not b.authorized and b.enable_start is None)
	if direct:
		check(b.live_fields.approval_checked, "Warm feed request did not show approval temperatures")
	nozzle.locked(b)
	print("PASS", slot, "FEED rejects invalid profiles, cold-range failures, panel cancellation and ordinary commands", flush=True)


def edges(b, *, interrupted=False):
	check(b.rises and b.enable_start is not None and b.enable_end is not None)
	check(not b.enable_on and not b.step_on and nozzle.POLL_US <= b.rises[0][0]-b.enable_start < FEED_PERIOD_LIMIT_US)
	check(len(b.rises) == len(b.falls))
	for i, ((rise, _, _, _), fall) in enumerate(zip(b.rises, b.falls, strict=True)):
		if interrupted and i == len(b.rises)-1:
			continue
		check(5 <= fall-rise <= 100, "Wrong E0 STEP high time", i, fall-rise)
	for (t1, w1, _, _), (t2, w2, _, _) in pairwise(b.rises):
		check(w2 == w1+1 and nozzle.POLL_US <= t2-t1 < FEED_PERIOD_LIMIT_US,
			"Feed did not use one fresh window per 4 ms", t2-t1, w1, w2)
	if not interrupted:
		check(b.falls[-1] <= b.enable_end <= b.stop_at, "E0 disabled at wrong point")


def run(b, reason):
	before = bytes(b.bus.bytes)
	rows = b.send(budget=1_800_000_000 if b.seed is None else 240_000_000)
	check(rows[:3] == ["CHECKING LOCKED", "SAMPLING LOCKED", "WAIT PANEL"] and rows[5] == "START", rows)
	check(b.authorized and b.watch == WATCHDOG and b.reset_pending and not b.window, rows)
	status = "DONE" if reason == "OK" else "ABORT"
	check(rows[-1] == f"{status} GROUPS {len(b.rises)} LOCKED RESET", rows)
	check(rows[-2].startswith("WINDOWS ") and rows[-2].endswith(" GUARD "+reason), rows)
	meters, report = nozzle.NOZZLE.fullmatch(rows[-4]), FEED.fullmatch(rows[-3])
	check(meters and report and b.locked_reports == 4 and b.stop_at is not None, rows)
	temperatures = [edge[3] for edge in b.rises]
	expected = (len(b.rises), b.rises[0][2], b.rises[-1][2], min(temperatures), max(temperatures)) if b.rises else (0,)*5
	check(tuple(map(int, report.groups())) == expected, "FEED report differs from modeled step edges", rows[-3], expected)
	check(bytes(b.bus.bytes) == before)
	nozzle.locked(b)
	return rows, meters


def complete_arm(image, slot, *, action="FEED"):
	b = fixture(image, slot, action=action)
	direct = bool(b.live_fields)
	rows, meters = run(b, "OK")
	edges(b)
	check(len(b.rises) == b.feed_steps and b.checkpoint is not None)
	check(b.enable_end-b.falls[-1] < nozzle.POLL_US, "E0 remained enabled after the feed")
	check(int(meters[8]) < b.rises[0][2] <= b.rises[-1][2] < int(meters[9]), rows[-4:])
	check(int(meters[9])-int(meters[8]) >= 30_000 and int(meters[1])-int(meters[9]) >= 20_000,
		"Feed did not preserve the hotend hold and cooldown", rows[-4])
	check(all(pin == nozzle.HEATER for _, pin, _ in b.actuator_edges) and b.cool_start and b.actuator_edges)
	progress = list(map(nozzle.NOZ.fullmatch, rows[6:-4]))
	check(progress and all(progress) and {m[4] for m in progress} == ({"3", "4", "5"} if direct else {"2", "3", "4", "5"}), rows)
	check(all(m[6] == "0" for m in progress), rows)
	if b.live_fields:
		b.live_fields.complete()
	return b, rows


def complete(image, slot, *, action="FEED"):
	from hotend_client_test import Bench

	b, rows = complete_arm(image, slot, action=action)
	# Replay the linked report through the host parser. Only the USB
	# transport and the post-reset status responses are simulated here.
	wire = Bench(action.lower(), rows, release=b.release_id)
	wire.run()
	check(wire.resets == 1 and wire.reports[-3] == rows[-1] and wire.actions == [f"BENCH {action}"])
	check(wire.reports[-1].startswith(f"Extruder commanded {b.feed_steps} pulses"), wire.reports[-3:])
	heating = "cold direct start" if b.live_fields else "60 C stage"
	print("PASS", slot, action, heating, f"215 C hold, {b.feed_steps} E0 edges, cooldown, shutdown and PC parser",
		rows[-3], flush=True)
	return b.checkpoint


def active_fault(image, slot, seed, fault, reason, *, action="FEED"):
	b = fixture(image, slot, fault, seed, action=action)
	run(b, reason)
	if fault == "feed direction start":
		check(b.bad_readback and b.enable_start is None and not b.rises and not b.falls)
		print("PASS", slot, "wrong direction input before enable, driver stayed off and no pulses", flush=True)
		return
	if fault == "feed cold entry":
		check(not b.rises and not b.falls and b.enable_start is not None and b.enable_end is not None)
		check(0 <= b.enable_end-b.enable_start <= 2*nozzle.POLL_US, "E0 stayed enabled after a cold reading")
		print("PASS", slot, fault, "zero steps and zero receipt fields; thermal checkpoint replay", flush=True)
		return
	edges(b)
	if fault == "feed link":
		check(FAULT_EDGE < len(b.rises) < b.feed_steps and b.link_at is not None)
		check(500_000 <= b.enable_end-b.link_at <= 505_000, "Wrong lost-link stop time", b.enable_end-b.link_at)
	else:
		expected = b.feed_steps if fault == "feed last readback" else b.fault_edge
		check(len(b.rises) == expected and b.enable_end-b.rises[-1][0] <= 2*nozzle.POLL_US,
			"Feed continued after fault", fault, len(b.rises), b.enable_end-b.rises[-1][0])
	if fault in ("feed readback", "feed last readback", "feed direction running"):
		check(b.bad_readback)
	elif fault == "feed DMA":
		check(b.dma.injected == 1)
	if fault == "feed live touch":
		check(b.feed_phase in b.live_fields.frames, "Touch stop did not exercise a completed feed display")
	print("PASS", slot, action, fault, len(b.rises),
		"edges, outputs locked before partial report; thermal checkpoint replay", flush=True)


def fault_vector(image, slot, seed):
	b = fixture(image, slot, "feed vector", seed)
	u = b.u
	b.tx.clear()
	b.rx.extend((byte, 0) for byte in b"BENCH FEED\n")
	u.emu_start(u.reg_read(arm.UC_ARM_REG_PC) | 1, 0, count=240_000_000)
	check(len(b.rises) == FAULT_EDGE and b.step_on and b.enable_on and not b.dma.gated)
	before = bytes(b.tx)
	reached_release = False

	def release(u, pc, width, context):
		nonlocal reached_release
		b.guard.locked_outputs()
		reached_release = True
		u.emu_stop()

	u.hook_add(UC_HOOK_CODE, release, begin=b.fault_release, end=b.fault_release)
	# Dispatch the real vector. Unicorn does not model NVIC timing or stacking.
	u.reg_write(arm.UC_ARM_REG_XPSR, (1 << 24) | 3)
	u.emu_start(b.get(b.get(VTOR)+12), 0, count=20_000)
	check(reached_release and bytes(b.tx) == before and not b.window and len(b.rises) == FAULT_EDGE)
	check(u.reg_read(arm.UC_ARM_REG_PRIMASK) == 1 and not b.reset_pending)
	edges(b, interrupted=True)
	nozzle.locked(b)
	print("PASS", slot, "HardFault with STEP high locks before I/O release; thermal checkpoint replay", flush=True)


def verify(image, *, directory=None, slot=None, revision=27):
	"""Check either linked slot or both by default. No build is started here."""
	directory = Path(directory) if directory is not None else firmware_f103.TARGETS[revision][0]
	slots = (slot,) if slot is not None else ("A", "B")
	identity = f"FIRMWARE_NAME:OpenQ5 F103 DEV-{revision}"
	with clock72.watchdog_schedule(revision), patch.object(Board, "output", directory), \
			patch.object(Board, "release_id", f"dev-{revision}"), patch.object(fast, "Fast", Board), \
			patch.object(fast, "IDENTITY", identity):
		if revision == 29:
			long_seed = complete(image, slots[0], action="FEED10")
		seed = complete(image, slots[-1])
		for name in slots:
			preflight(image, name)
			for fault, reason in (("feed stop", "LINK"), ("feed link", "LINK"), ("feed touch", "PANEL"),
					("feed DMA", "ADC DMA"), ("feed readback", "FEED PINS"), ("feed last readback", "FEED PINS"),
					("feed direction start", "FEED DIR"), ("feed direction running", "FEED PINS"),
					("feed cold", "FEED TEMP"), ("feed cold entry", "FEED TEMP")):
				active_fault(image, name, seed, fault, reason)
			if revision >= 28:
				active_fault(image, name, seed, "feed live touch", "PANEL")
			if revision == 29:
				active_fault(image, name, long_seed, "feed live touch", "PANEL", action="FEED10")
			fault_vector(image, name, seed)


if __name__ == "__main__":
	verify(firmware_f103.images(revision=27))
