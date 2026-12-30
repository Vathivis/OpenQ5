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
		if self.clock-self.ping >= 40000:
			self.rx.append((ord("."), 0))
			self.ping = self.clock
		self.put(COUNTER, (-self.clock-self.dry_clock) & 0xffffff, 4)

	def watch_panel(self, slot):
		_, syms = unpack_slot((self.output/(slot+".elf")).read_bytes(), slot)
		self.release = []

		def poll(u, pc, width, context):
			if self.phase != "panel" or self.accepted is not None:
				return
			held = 28_500_000 <= self.clock < 29_890_000
			self.sensors.touch[0xd0], self.sensors.touch[0x90] = PRESSED if held else (0, 0)
			if held:
				self.pressed += 1
			elif self.pressed:
				self.released += 1
				self.release.append(self.clock)

		def accepted(u, pc, width, context):
			# Stop a valid request at the next link check. Distinguish
			# permission from START and verify that neither path moves.
			check(self.accepted is None)
			self.accepted = self.clock
			self.rx.append((ord("M"), 0))

		for name, hook in (("diag_touch", poll), ("q5_bench_running", accepted)):
			addr = syms[name] & ~1
			self.u.hook_add(UC_HOOK_CODE, hook, begin=addr, end=addr)


def replay(image, revision, slot, end):
	raw, slots, names = image
	source = raw if slot == "A" else ref.slot_b(raw, slots["B"])
	# The bench requires the identified Q5 panel in either flash slot.
	lcd = 0x8552
	with patch.object(ref.board, "IDENTITY", f"FIRMWARE_NAME:OpenQ5 F103 DEV-{revision}"):
		b = Panel(source, names, "LOWER", "deadline", lcd)
		b.output = TARGETS[revision][0]
		b.watch_panel(slot)
		b.boot(slot)
	b.put(ref.RCC+0x24, 1 << 29, 4)
	ref.board.profile(b, b"grid=13\nrim=89\n", jobs=0)
	# With no initial shift, the third release check is at 29.977500 s.
	# In B offset the 640750 us scan to wrap SysTick during that read.
	b.shift = end-29_977_500
	if slot == "B":
		b.dry_clock = (1 << 25)-(LIMIT-1000)-640750
	rows = b.send(budget=150000000)
	check(b.pressed >= 26 and b.release == [end-82500, end-42500, end-2500], b.release, rows)
	check(0 < end-b.heard < 100000)
	if slot == "B" and end in (LIMIT-1, LIMIT):
		check(b.dry_clock+b.release[-1] < (1 << 25) <= b.dry_clock+end)
	# Preserve a positive control for the prior late acceptance.
	allowed = revision == 13 or end < LIMIT
	check(b.accepted == (end if allowed else None), revision, slot, end, rows)
	if not allowed:
		check(b.clock == end)
	reason = "STATE CHANGED" if allowed else "PANEL TIMEOUT"
	check(rows == ["CHECKING LOCKED", "SAMPLING LOCKED", "WAIT PANEL", "Error:Bench blocked "+reason], rows)
	b.expect("BENCH REFERENCE", "Error:Stopped. Reset required.")
	check(not b.watch and not b.enabled and not b.edges and not b.heat and not b.reset_pending)
	check(not b.erase and not b.program)
	b.guard.check_idle()
	print("PASS panel", revision, slot, end, "us", reason, "no START or retry", flush=True)


def verify(prior, candidate):
	replay(prior, 13, "A", LIMIT+4500)
	for slot in ("A", "B"):
		for end in (LIMIT-1, LIMIT, LIMIT+4500):
			replay(candidate, 14, slot, end)


if __name__ == "__main__":
	verify(images(True, revision=13), images(True, revision=14))
