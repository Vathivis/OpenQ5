# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Test the timing and temporary profile client through the DEV-05 through DEV-14 UARTs."""
import sys

from controller_client import measure, run, timing
from controller_client_test import SplitCable
from diagnostic_f103 import check
from firmware_f103 import images
from timing_test import Timed
from usb_test import rejected


def bad_reports():
	rows = ["TIMING ONLY PATH / COMPLETE", "EVENTS 782 IRQ 782 US 723950 LATE 23 ISR 8",
		"MODEL STEPS XYZE 775 660 389 0", "REFILLS 33 SAMPLES 10 FAULT 0"]
	for i in range(len(rows)):
		bad = list(rows)
		bad[i] = "unexpected"
		rejected(timing, bad)
	rejected(timing, rows[:-1])
	rejected(timing, rows+["extra"])
	for old, new in (("PATH", "FAST"), ("COMPLETE", "INTERRUPT"), ("IRQ 782", "IRQ 781"),
			("US 723950", "US 723926"), ("US 723950", "US 724178"), ("LATE 23", "LATE 51"),
			("389 0", "389 1"), ("REFILLS 33", "REFILLS 0"), ("SAMPLES 10", "SAMPLES 2"),
			("FAULT 0", "FAULT 4")):
		commands = []

		def command(line):
			commands.append(line)
			if len(commands) == 1:
				return rows
			if len(commands) == 2:
				return ["TIMING ONLY QUEUED"]
			return [r.replace(old, new) for r in rows]

		rejected(measure, command, "path", lambda _: None, lambda: 0, lambda _: None)
		check(commands == ["TIMING?", "TIMING PATH", "TIMING?"])

	# DEV-05 once returned 45 events and 51 steps during a real run.
	# DEV-06 must reject a torn snapshot before requesting another one.
	valid = ["TIMING ONLY FAST / RUNNING", "EVENTS 45 IRQ 45 US 42000 LATE 14 ISR 97",
		"MODEL STEPS XYZE 45 45 45 0", "REFILLS 1 SAMPLES 3 FAULT 0"]
	for old, new in (("45 45 45 0", "51 51 51 0"), ("45 45 45 0", "45 45 44 0"),
			("IRQ 45", "IRQ 46"), ("45 45 45 0", "45 45 45 1"), ("FAULT 0", "FAULT 3")):
		replies = iter([rows, ["TIMING ONLY QUEUED"], [r.replace(old, new) for r in valid]])
		message = rejected(measure, lambda _: next(replies), "fast", lambda _: None, lambda: 0,
			lambda _: None, coherent=True)
		check("Inconsistent" in message and not list(replies))


def verify(raw, names, *, revision=5):
	from development_test import Development
	from descent_test import Descent
	from sensing_test import Sensing
	from reference_test import ReferenceBoard
	from park_test import ParkBoard
	from full_home_test import FullHomeBoard
	from contact_test import ContactBoard
	from two_pass_test import PrehomeBoard, TwoPassBoard
	bad_reports()
	b = {5: Timed, 6: Development, 7: Descent, 8: Sensing, 9: ReferenceBoard, 10: ParkBoard,
		11: FullHomeBoard, 12: ContactBoard, 13: TwoPassBoard, 14: PrehomeBoard}[revision](raw, names).boot()
	cable = SplitCable(b)
	link = cable.client()
	now = 0
	sparse = False

	def advance(dt):
		nonlocal now
		now += dt
		if dt == .5:
			for _ in range(600):
				b.tick_us(0)
		elif not b.running:
			b.tick_us(100000)
		else:
			last = b.elapsed_timer
			for i in range(800):
				if not b.running:
					break
				b.fire(b.interrupts%24)
				# At the end of the circle 12 compares can take 46 ms.
				# Run the foreground by elapsed time as well as event count.
				if i%12 == 11 or (not sparse and b.elapsed_timer-last >= 5000):
					b.tick_us(0)
					last = b.elapsed_timer
			b.tick_us(0)

	def invoke(action, **options):
		return run(link, action, clock=lambda: now, pause=advance, report=lambda *args: None, **options)

	for grid, rim in ((4, 0), (14, 0), (13, 88), (None, 89), (13.0, 0), ("9 M24", 0)):
		rejected(invoke, "grid", grid=grid, rim=rim)
	rejected(invoke, "path", grid=13)
	rejected(invoke, "start")
	check(not cable.records and invoke("status").state == 0)
	if revision == 5:
		rejected(invoke, "arc")
	b.schedule("PATH")
	check(invoke("status").status == "RUNNING")
	rejected(invoke, "fast")
	check(b.running and not any(line.startswith(b"TIMING ") and line != b"TIMING AGE?\n" for line in cable.records))
	b.expect("TIMING CANCEL", "ok")
	b.closed()
	cases = [("path", 782), ("fast", 3200)]
	if revision >= 6:
		# Preserve the original client cadence as a fault injection.
		# At compare 1099 the last good sample is 128738 us old.
		sparse = True
		rejected(invoke, "arc")
		r = timing(b.command("TIMING?")[:-1])
		check((r.status, r.events, r.fault) == ("INTERRUPT", 1098, 4), r)
		b.closed()
		sparse = False
		cases.append(("arc", 1110))
	for action, expected in cases:
		r = invoke(action)
		check(r.events == expected and (r.late_us, r.isr_us, r.fault) == (23, 8, 0))
		b.closed()
	r = invoke("grid", grid=13, rim=89)
	check((r.contacts, r.ticks, r.ms, r.steps) == (169, 338120, 518969, (275068, 268486, 223010, 0)))
	check(cable.records.count(b"M503\n") == 2 and not b.card.starts)
	requests = [b"TIMING ARC\n"] if revision >= 6 else []
	requests += [f"TIMING {name.upper()}\n".encode() for name, _ in cases]
	check(cable.records.count(b"TIMING AGE?\n") == (5 if revision >= 7 else 0))
	check([line for line in cable.records if line != b"TIMING AGE?\n" and line.startswith((b"TIMING ", b"SIM "))] ==
		requests+[b"SIM PROFILE grid=13 rim=89\n"])
	b.idle()
	print(f"PASS DEV-{revision:02} client, split reads, active timer ownership, 169 contacts and malformed reports", flush=True)


if __name__ == "__main__":
	check(len(sys.argv) == 1)
	raw, _, names = images(True, timed=True)
	verify(raw, names)
