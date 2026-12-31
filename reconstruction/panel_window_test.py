# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Replay the panel deadline on linked ARM slots. No physical I/O."""
from unittest.mock import patch

from unicorn import UC_HOOK_CODE
from diagnostic_f103 import check
from firmware_bench_test import COUNTER, PRESSED
from firmware_f103 import images, TARGETS
import reference_test as ref
from two_pass_test import TwoPass
from usb_f103 import unpack_slot

LIMIT = 30_000_000
MINUTE = 60_000_000
COUNTER_PERIOD = 1 << 24


class Panel(TwoPass):
	accepted = None

	def time_step(self):
		if self.phase != "panel":
			return super().time_step()
		# Synthetic SysTick intervals, including a shift before the first
		# poll. Each host period is received through the modeled UART.
		if not self.clock:
			self.clock = self.ping = self.shift
		self.clock += 2500
		if self.clock-self.ping >= self.heartbeat_period:
			self.rx.append((ord("."), 0))
			self.ping = self.clock
		self.put(COUNTER, (-self.clock-self.dry_clock) & 0xffffff, 4)

	def watch_panel(self, slot):
		_, syms = unpack_slot((self.output/(slot+".elf")).read_bytes(), slot)
		self.release = []

		def poll(u, pc, width, context):
			if self.phase != "panel" or self.accepted is not None:
				return
			held = self.touch_deadline-1_500_000 <= self.clock < self.touch_deadline-110_000
			self.sensors.touch[0xd0], self.sensors.touch[0x90] = PRESSED if held else (0, 0)
			if held:
				self.pressed += 1
			elif self.pressed:
				self.released += 1
				self.release.append(self.clock)
				if self.input_fault and self.released == 2:
					self.contacts = 1

		def accepted(u, pc, width, context):
			# Stop a valid request at the next link check. Distinguish
			# permission from START and verify that neither path moves.
			check(self.accepted is None)
			self.accepted = self.clock
			self.rx.append((ord("M"), 0))

		for name, hook in (("diag_touch", poll), ("q5_bench_running", accepted)):
			addr = syms[name] & ~1
			self.u.hook_add(UC_HOOK_CODE, hook, begin=addr, end=addr)


def replay(image, revision, slot, end, *, touch_deadline=None, heartbeat_period=40_000, input_fault=False):
	raw, slots, names = image
	source = raw if slot == "A" else ref.slot_b(raw, slots["B"])
	limit = MINUTE if revision >= 21 else LIMIT
	# The bench requires the identified Q5 panel in either flash slot.
	lcd = 0x8552
	with patch.object(ref.board, "IDENTITY", f"FIRMWARE_NAME:OpenQ5 F103 DEV-{revision}"):
		b = Panel(source, names, "LOWER", "deadline", lcd)
		b.output = TARGETS[revision][0]
		b.touch_deadline = limit if touch_deadline is None else touch_deadline
		b.heartbeat_period = heartbeat_period
		b.input_fault = input_fault
		b.watch_panel(slot)
		b.boot(slot)
	b.put(ref.RCC+0x24, 1 << 29, 4)
	ref.board.profile(b, b"grid=13\nrim=89\n", jobs=0)
	# Shift the test clock to finish the third release just before or
	# exactly at the chosen deadline. B wraps SysTick during that read.
	b.shift = end-(b.touch_deadline-22_500)
	rollover = (2 if revision < 21 else 4)*COUNTER_PERIOD
	if slot == "B":
		b.dry_clock = rollover-(limit-1000)-640750
	rows = b.send(budget=150000000)
	releases = [end-82_500, end-42_500, end-2_500]
	expected = releases[:2] if input_fault else releases
	# The long-link control changes UART reads between touch polls.
	# Only the deadline cases require the final check at an exact tick.
	tolerance = 0 if heartbeat_period == 40_000 else 100_000
	check(b.pressed >= 26 and len(b.release) == len(expected) and
		all(abs(actual-wanted) <= tolerance for actual, wanted in zip(b.release, expected)), b.release, rows)
	check(0 < b.clock-b.heard < (500_000 if revision >= 20 else 100_000), b.clock, b.heard)
	if slot == "B" and end in (limit-1, limit) and not input_fault:
		check(b.dry_clock+b.release[-1] < rollover <= b.dry_clock+end)
	if revision >= 21 and end in (limit-1, limit) and not input_fault:
		check((b.dry_clock+end)//COUNTER_PERIOD-b.dry_clock//COUNTER_PERIOD >= 3)
	# Preserve a positive control for the prior late acceptance.
	allowed = not input_fault and (revision == 13 or end < limit)
	if allowed:
		check(b.accepted is not None and abs(b.accepted-end) <= tolerance, revision, slot, end, rows)
	else:
		check(b.accepted is None, revision, slot, end, rows)
	if input_fault:
		check(b.contacts == 1 and releases[1] < b.clock < releases[2], b.clock, b.contacts)
	elif not allowed:
		check(b.clock == end)
	reason = "PANEL INPUT" if input_fault else "STATE CHANGED" if allowed else "PANEL TIMEOUT"
	check(rows == ["CHECKING LOCKED", "SAMPLING LOCKED", "WAIT PANEL", "Error:Bench blocked "+reason], rows)
	b.expect("BENCH REFERENCE", "Error:Stopped. Reset required.")
	check(not b.watch and not b.enabled and not b.edges and not b.heat and not b.reset_pending)
	check(not b.directions and not b.authorized and not b.groups)
	check(not b.erase and not b.program)
	b.guard.check_idle()
	print("PASS panel", revision, slot, b.accepted if allowed else b.clock, "us", reason, "no START or retry", flush=True)


def verify(prior, candidate):
	replay(prior, 13, "A", LIMIT+4500)
	for slot in ("A", "B"):
		for end in (LIMIT-1, LIMIT, LIMIT+4500):
			replay(candidate, 14, slot, end)


def verify_minute(image):
	for slot in ("A", "B"):
		for end in (MINUTE-1, MINUTE):
			replay(image, 21, slot, end)
	replay(image, 21, "A", 40_000_000, touch_deadline=40_000_000, heartbeat_period=200_000)
	replay(image, 21, "B", MINUTE-1, input_fault=True)


if __name__ == "__main__":
	verify(images(True, revision=13), images(True, revision=14))
