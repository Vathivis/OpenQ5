# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Exercise the fixed USB cleaning cycle with linked ARM and modeled inputs."""
from pathlib import Path
import re
from unittest.mock import patch

import clock72_board_test as clock72
from diagnostic_f103 import check
from diagnostic_gpio import RCC
from diagnostic_test import USART
import fast_board_test as fast
from firmware_bench_test import CANCEL, COUNTER, WATCHDOG
from firmware_test import Native
import hotend_board_test as nozzle


WAIT = "WAIT USB CLEAN"
HEAD = ["CHECKING LOCKED", "SAMPLING LOCKED", WAIT]
LINK = "Error:Bench blocked CLEAN LINK"
TARGET, BED_TARGET, BED_DUTY, FEED_LENGTH = 24, 28, 36, 264


class CleanGuard(nozzle.HotendGuard):
	def checked_activation(self, output):
		b = self.board
		check(output == nozzle.HEATER and b.stop_at is None, "Only the nozzle heater may turn on")
		check(b.authorized and b.wait_at is not None and b.first_dot > b.wait_at and b.watch == WATCHDOG,
			"Heater enabled without a fresh USB heartbeat and watchdog")
		check(b.fast and b.get(clock72.CFGR) == clock72.FAST_CFGR and not b.dma.gated,
			"Heater enabled outside the validated clock and ADC window")
		check(b.dry_end-b.dry_start == 160*32 and len(b.dma.records) >= 320,
			"Heater enabled before both locked scans")
		check(b.controller and b.get(b.controller+8) >= 3, "Heater enabled before three accepted samples")
		check(b.get(b.controller+TARGET) == 2150 and self.companions_held(output),
			"Unexpected heater target or active companion output")
		check(self.held((output[0], output[1], int(b.requested[output]))), "Unexpected heater mode or latch")
		if not b.actuator_edges:
			check(all(record[:2] == (32, 32) for record in b.dma.records[:320]), "Incomplete locked DMA scan")


class Board(nozzle.Board):
	mode = "HOTEND"
	tests = {"LOWER": "CLEAN"}
	uses_live_panel = True

	def __init__(self, *args, **kwargs):
		super().__init__(*args, **kwargs)
		self.guard = CleanGuard(self)
		self.wait_at = None
		self.first_dot = 0

	def time_step(self):
		# The positive path supplies only serial input. A touch in the
		# stop case must refuse the request before any heartbeat.
		self.clock += 3500
		reply_due = self.phase == "usb clean" and self.clock-self.wait_at >= 100_000
		if reply_due and self.fault == "touch stop":
			self.sensors.touch[0xd0], self.sensors.touch[0x90] = CANCEL
		ready = self.phase == "run" or (reply_due and self.fault not in ("missing", "touch stop"))
		if ready and self.clock-self.ping >= 50_000:
			self.rx.append((ord("."), 0))
			self.ping = self.clock
		self.put(COUNTER, (-self.clock-self.dry_clock) & fast.MASK, 4)

	def read(self, u, access, addr, width, value, context):
		if (addr == USART+4 and self.wait_at is not None and not self.first_dot and
				self.rx and self.rx[0] == (ord("."), 0)):
			self.first_dot = self.clock
		super().read(u, access, addr, width, value, context)

	def write(self, u, access, addr, width, value, context):
		if addr == RCC+0x24 and self.phase == "usb clean":
			check(width == 4 and value == (1 << 24 | 1 << 29) and not self.cleared and not self.watch)
			check(self.first_dot > self.wait_at and not self.enabled and not self.pressed and not self.released)
			self.guard.locked_outputs()
			self.cleared = True
			return
		if addr == USART+4 and value == 10 and self.tx.endswith(b"\nSTART\r") and self.phase == "usb clean":
			# The shared model treats START as proof of a physical hold.
			# Validate the USB admission here and forward the real UART write.
			check(self.first_dot > self.wait_at and self.cleared and not self.watch and not self.fast and not self.authorized)
			check(not self.pressed and not self.released and not self.dry)
			self.guard.locked_outputs()
			Native.write(self, u, access, addr, width, value, context)
			self.phase, self.start_time, self.authorized = "run", self.clock, True
			self.active_start = len(self.sensors.samples)
			return
		super().write(u, access, addr, width, value, context)
		if addr == USART+4 and value == 10 and self.tx.endswith(b"\nWAIT USB CLEAN\r\n"):
			check(self.dry and not self.watch and not self.authorized and self.wait_at is None)
			self.guard.locked_outputs()
			self.dry_end = len(self.sensors.samples)
			self.dry = False
			self.phase, self.wait_at = "usb clean", self.clock

	def observe_tick(self, u, pc, width, context):
		super().observe_tick(u, pc, width, context)
		check(self.get(self.controller+TARGET) in (0, 2150), "CLEAN target changed")
		check(not any(self.get(self.controller+offset) for offset in (BED_TARGET, BED_DUTY, FEED_LENGTH)),
			"CLEAN enabled the bed or selected a feed")

	def fast_time(self):
		super().fast_time()
		if self.fault == "serial stop" and self.requested[nozzle.HEATER] and self.injected_at is None:
			self.rx.extend((byte, 0) for byte in b"M112\n")
			self.injected_at = self.clock


def admission(image, slot):
	b = fast.fixture(image, slot, "LOWER", "missing")
	for command in ("BENCH CLEAN 215", "BENCH CLEAN S215", "BENCH CLEANER"):
		b.expect(command, "Error:Command disabled")
	b.put(RCC+0x24, 0, 4)
	check(b.send() == [HEAD[0], "Error:Bench blocked WATCHDOG CHECK"])
	nozzle.locked(b)
	check(not b.watch and not b.actuator_edges and not b.authorized)
	b.put(RCC+0x24, 1 << 29, 4)
	rows = b.send(budget=170_000_000)
	check(rows == [*HEAD, LINK], rows)
	check(not b.watch and not b.actuator_edges and not b.authorized and not b.first_dot)
	check(b.dry_end-b.dry_start == 160*32, "Request did not scan locked inputs")
	nozzle.locked(b)
	b = fast.fixture(image, slot, "LOWER", "missing")
	b.tests = {"LOWER": "HOTEND"}
	rows = b.send(budget=170_000_000)
	check(rows == [*HEAD[:2], "WAIT PANEL", "Error:Bench blocked PANEL LINK"], rows)
	check(not b.watch and not b.actuator_edges and not b.pressed and not b.released)
	nozzle.locked(b)
	print("PASS", slot, "exact command, prior WATCH, fresh USB heartbeat and retained HOTEND panel approval", flush=True)


def early_stop(image):
	b = fast.fixture(image, "A", "LOWER", "missing")
	# Append a dot in the same UART burst as the command line.
	b.tests = {"LOWER": "CLEAN\n."}
	rows = b.send(budget=170_000_000)
	check(rows[:2] == HEAD[:2] and rows[-1] == "Error:Bench blocked SERIAL", rows)
	check(b.wait_at is None and not b.watch and not b.actuator_edges and not b.authorized)
	nozzle.locked(b)
	b = fast.fixture(image, "B", "LOWER", "touch stop")
	rows = b.send(budget=170_000_000)
	check(rows == [*HEAD, "Error:Bench blocked CLEAN STOP"], rows)
	check(not b.first_dot and not b.watch and not b.actuator_edges and not b.authorized)
	nozzle.locked(b)
	print("PASS queued dot and touch on the stop screen refuse CLEAN before heater enable", flush=True)


def run(image, slot, fault, reason):
	b = fast.fixture(image, slot, "LOWER", fault)
	before = bytes(b.bus.bytes)
	if fault == "full trace":
		b.sensors.inputs[11] = 450
	rows = b.send(budget=1_800_000_000 if fault == "full trace" else 260_000_000)
	status = "DONE" if reason == "OK" else "ABORT"
	check(rows[:3] == HEAD and rows[5] == "START" and len(rows) >= 9, rows)
	for name, row in zip(("TOOL", "BED"), rows[3:5], strict=True):
		check(re.fullmatch(rf"{name} +\d+\.\d C +ADC \d+", row), row)
	check(rows[-1] == f"{status} GROUPS 0 LOCKED RESET", rows)
	check(rows[-2].startswith("WINDOWS ") and rows[-2].endswith(" GUARD "+reason), rows)
	check(b.authorized and b.watch == WATCHDOG and b.reset_pending and not b.window and b.stop_at is not None)
	check(b.first_dot > b.wait_at and not b.pressed and not b.released and b.locked_reports == 3)
	check(bytes(b.bus.bytes) == before)
	nozzle.locked(b)
	summary = nozzle.NOZZLE.fullmatch(rows[-3])
	progress = [nozzle.NOZ.fullmatch(row) for row in rows[6:-3]]
	check(summary and int(summary[7]) == 0 and all(m and m[6] == "0" for m in progress), rows)
	edges = b.actuator_edges
	check(edges and edges[0][2] and not edges[-1][2] and edges[-1][0] <= b.stop_at)
	check(all(pin == nozzle.HEATER for _, pin, _ in edges))
	if fault == "full trace":
		check({m[4] for m in progress} == {"3", "4", "5"}, rows)
		check(b.cool_start and edges[-1][0] <= b.cool_start and b.stop_at-b.cool_start >= 19_990_000)
		check(all(m[5] == "0" for m in progress if m[4] == "5"), "Nonzero duty reported during cooling")
		elapsed, hold, off = int(summary[1]), int(summary[8]), int(summary[9])
		check(hold > 0 and 30_000 <= off-hold <= 30_125 and 20_000 <= elapsed-off <= 20_125 and
			int(summary[15])-int(summary[3]) >= 50, rows[-3])
		for (start, _, on), (stop, _, off) in zip(edges[::2], edges[1::2], strict=True):
			check(on and not off and 0 < stop-start <= 75_000)
	else:
		limit = 550_000 if fault == "link" else 2*nozzle.POLL_US
		check(b.injected_at is not None and edges[0][0] <= b.injected_at <= b.stop_at <= b.injected_at+limit,
			"CLEAN did not lock within the stop deadline", fault)
	print("PASS", slot, "USB CLEAN", fault, rows[-3], flush=True)
	return rows


def verify(image, *, directory, release="dev-29c"):
	"""Check both linked slots and return the completed ARM serial trace."""
	check(release in ("dev-29c", "dev-30"))
	with clock72.watchdog_schedule(29), patch.object(Board, "output", Path(directory)), \
			patch.object(Board, "release_id", release), patch.object(fast, "Fast", Board), \
			patch.object(fast, "IDENTITY", f"FIRMWARE_NAME:OpenQ5 F103 {release.upper()}"):
		for slot in ("A", "B"):
			admission(image, slot)
			run(image, slot, "serial stop", "LINK")
			run(image, slot, "link", "LINK")
		early_stop(image)
		run(image, "B", "live touch", "PANEL")
		run(image, "B", "ADC rail", "ADC RAIL")
		run(image, "B", "wrong output", "NOZ PINS")
		return run(image, "B", "full trace", "OK")
