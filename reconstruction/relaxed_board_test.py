# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Exercise DEV-20 linked timeouts, motion and interlocks with modeled pins."""
from itertools import pairwise
from struct import pack_into
from unittest.mock import patch

from elftools.elf.elffile import ELFFile
from unicorn import UC_HOOK_CODE

from bench_client import RELAXED_SCAN, check_reference
import cold_window_test
from diagnostic_f103 import check
import fast_board_test as fast
from fast_route_test import ramp, run as fast_route
from firmware_bench_test import COUNTER
from firmware_f103 import TARGETS, images
from machine import Machine, SRAM
import relaxed_client_test
import relaxed_home_test
from usb_f103 import SLOTS, PREFIX, unpack_slot


def heartbeat(slot, data, directory, *, fast_ticks=8):
	# Run the shipping receiver against the 24-bit downcounter at both
	# clock rates. A late byte cannot revive an expired session.
	with (directory/(slot+".elf")).open("rb") as f:
		symbols = {s.name: s.entry.st_value for s in ELFFile(f).get_section_by_name(".symtab").iter_symbols()}
	m = Machine({SLOTS[slot]: bytes(PREFIX)+data}, {})
	last = SRAM+0xd000
	check(symbols["__bss_end"] < last)
	for ticks in (1, fast_ticks):
		m.write(symbols["fast"], int(ticks != 1))
		for age, byte, expected in ((150000, None, 1), (499999, None, 1), (500000, None, 0),
				(499999, 46, 1), (500000, 46, 0), (1, 77, 0), (1, 0x12e, 0)):
			then = 256
			now = (then-age*ticks) & 0xffffff
			m.write(last, then)
			m.write(symbols["tail"], 0)
			m.write(symbols["head"], int(byte is not None))
			m.write(symbols["fifo"], byte or 0, 2)
			m.write(symbols["period_time"], now)
			m.feed(COUNTER, [now]*(2 if expected else 1))
			ok, = m.run(symbols["connected"], [last], list(range(13)), 1, 10000, 0)
			check(ok == expected and m.read(last) == (now if expected and byte else then), ticks, age, byte)
	print("PASS", slot, "heartbeat across timer wrap, 499999/500000 us, stale, stop and serial error", flush=True)


class Relaxed(fast.Fast):
	def advance_us(self, us):
		self.clock += us
		self.fast += us*self.ticks_per_us
		self.put(COUNTER, (self.started_with-self.fast) & fast.MASK, 4)

	def observe(self, slot):
		super().observe(slot)
		if self.fault not in ("chatter", "overdue"):
			return
		_, syms = unpack_slot((self.output/(slot+".elf")).read_bytes(), slot)
		entry = syms["q5_reference_tick"] & ~1
		self.delays = []

		def work(u, pc, width, context):
			# Delay planning after the scheduler selected this tick. The
			# next physical pulse must still wait its entire own period.
			if self.fault == "overdue" and len(self.groups) == 64:
				self.advance_us(2600)
			elif self.fault == "chatter" and (self.stage, self.counts[self.stage][0]) in ((0, 2), (2, 4)):
				self.delays.append(len(self.groups))
				self.advance_us(2220)

		self.u.hook_add(UC_HOOK_CODE, work, begin=entry, end=entry)

	def fast_time(self):
		window = len(self.sensors.samples)-self.prev_samples == 32
		super().fast_time()
		if self.fault != "chatter":
			return
		n = len(self.groups)
		# Whole, electrically valid windows outside both former limits.
		if 64 <= n < 68:
			self.sensors.inputs.update({11: 3700, 10: 4050})
		elif n == 68:
			self.sensors.inputs.update({11: 3936, 10: 3944})
		if window and n in (67, 68):
			self.advance_us((1250 if n == 67 else 526)-350)


def home(image):
	b = fast.fixture(image, "B", "LOWER", "chatter")
	data = b.bus.bytes
	pack_into("<h", data, 893, 27)
	fast.recheck(data)
	before = bytes(data)
	b.expect("BENCH?", "CHECKING LOCKED", "COLD INPUTS OPEN SETTINGS OK SD OK", "ok")
	b.expect("BENCH GRID", "CHECKING LOCKED", "Error:Bench blocked GRID PROFILE")
	check(not b.watch and not b.edges and not b.enabled)
	b.distance = [146, 88, 62]
	rows = b.send(budget=170000000)
	check(rows[:3] == ["CHECKING LOCKED", "SAMPLING LOCKED", "WAIT PANEL"] and rows[5] == "START", rows)
	check(b.cleared and b.authorized and len(b.enabled) == 2 and b.dry_end-b.dry_start == 160*32)
	check(b.calibrated_at == b.active_start and b.groups[0][3] >= b.calibrated_at+163*32)
	check(all(t2-t1 >= 625 and n2-n1 >= 32 for (_, t1, _, n1), (_, t2, _, n2) in pairwise(b.groups)))
	fast.disarmed(b)
	check(b.closed and b.chatter and b.fast > fast.MASK and not b.contacts)
	expected = [[146, 88, 62], [160]*3, [160]*3, [187, 178, 160], [640]*3]
	check(b.counts == expected and b.turns == [True, False, True, False] and bytes(data) == before)
	masks = [(stage, sum(1 << i for i in range(3) if n < counts[i]))
		for stage, counts in enumerate(expected) for n in range(max(counts))]
	check(masks == [(phase, mask) for phase, _, mask, _ in b.groups])
	check(b.line == (0, 0, 17322, 0, 0, 16682, 1200, 300) and b.distance == [827, 818, 800])
	check(rows[-1] == "DONE GROUPS 1293 LOCKED RESET", rows)
	check(len(b.sensors.samples)-b.active_start == (160+1308)*32)
	report = RELAXED_SCAN.fullmatch(rows[-2])
	check(report and report[8] == "OK", rows)
	windows, single, longest, difference, slow, late, lag = map(int, report.groups()[:7])
	check((windows, single, longest, slow) == (1308, 4, 1250, 2) and difference > 50, rows)
	check(late >= 2 and 2220 <= lag <= 2500, rows)
	check_reference([*rows[6:11], rows[-2]], rows[-1], (27, 18, 0), b.release_id, limit=17642, edge_profile=True)
	check(b.delays == [2, 310], b.delays)
	for stage in range(5):
		times = [t for p, t, _, _ in b.groups if p == stage]
		dt = [y-x for x, y in pairwise(times)]
		if stage == 0:
			check(all(us >= ramp(i) for i, us in enumerate(dt, 1)))
			check(dt[1] >= ramp(2)+2220 and min(dt[54:]) < 1000)
			cruise = [us for i, us in enumerate(dt, 1) if ramp(i-1) == ramp(i) == 625]
			check(rows[-3] == f"FAST US SEEK:{len(cruise)}/{sum(cruise)} LEVEL:0/0 MAX:{max(cruise)}", rows)
		if stage in (1, 3):
			check(all(us >= ramp(i, 160) for i, us in enumerate(dt[:159], 1)) and min(dt[55:101]) < 1000)
		if stage == 2:
			check(min(dt) >= 15000 and dt[3] >= 17220)
		if stage == 3:
			check(len(dt[159:]) == 27 and min(dt[159:]) >= 15000)
		if stage == 4:
			check(times[0]-b.started >= 1444 and dt[-1] >= 1444 and min(dt) < 1000)
	print("PASS linked trim 27, exact grid refusal, raw and window excursions, late ramp and repeat, no catch-up", rows[-2], flush=True)


def verify(image, *, revision=20):
	check(revision in (20, 21))
	directory = TARGETS[revision][0]
	relaxed_client_test.verify(revision=revision)
	relaxed_home_test.run(directory/"A.elf", revision=revision)
	fast_route(revision=revision)
	cold_window_test.verify(image[1], revision=revision)
	if revision == 21:
		from panel_window_test import verify_minute
		verify_minute(image)

	class Board(Relaxed):
		release_id = f"dev-{revision}"
		output = directory

	with patch.object(fast, "Fast", Board), patch.object(fast, "IDENTITY", f"FIRMWARE_NAME:OpenQ5 F103 DEV-{revision}"):
		for slot, data in image[1].items():
			heartbeat(slot, data, directory)
			fast.locked(image, slot)
		fast.refusals(image)
		fast.active_stops(image)
		b, rows = fast.motion(image, "A", "overdue")
		check(len(b.groups) == 64 and rows[-1] == "ABORT GROUPS 64 LOCKED RESET", rows)
		check(rows[-2].endswith(" GUARD HOME DEADLINE"), rows)
		print("PASS excessive planning delay prevented group 65", flush=True)
		home(image)


if __name__ == "__main__":
	verify(images(True, revision=20))
