# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Test the timing and temporary profile client through the DEV-05 UART."""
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


def verify(raw, names):
	bad_reports()
	b = Timed(raw, names).boot()
	cable = SplitCable(b)
	link = cable.client()
	now = 0

	def advance(dt):
		nonlocal now
		now += dt
		if dt == .5:
			for _ in range(600):
				b.tick_us(0)
		elif not b.running:
			b.tick_us(100000)
		else:
			for i in range(800):
				if not b.running:
					break
				b.fire(b.interrupts%24)
				if i%12 == 11:
					b.tick_us(0)
			b.tick_us(0)

	def invoke(action, **options):
		return run(link, action, clock=lambda: now, pause=advance, report=lambda *args: None, **options)

	for grid, rim in ((4, 0), (14, 0), (13, 88), (None, 89), (13.0, 0), ("9 M24", 0)):
		rejected(invoke, "grid", grid=grid, rim=rim)
	rejected(invoke, "path", grid=13)
	rejected(invoke, "start")
	check(not cable.records and invoke("status").state == 0)
	b.schedule("PATH")
	rejected(invoke, "fast")
	check(b.running and not any(line.startswith(b"TIMING ") for line in cable.records))
	b.expect("TIMING CANCEL", "ok")
	b.closed()
	for action, expected in (("path", 782), ("fast", 3200)):
		r = invoke(action)
		check(r.events == expected and (r.late_us, r.isr_us, r.fault) == (23, 8, 0))
		b.closed()
	r = invoke("grid", grid=13, rim=89)
	check((r.contacts, r.ticks, r.ms, r.steps) == (169, 338120, 518969, (275068, 268486, 223010, 0)))
	check(cable.records.count(b"M503\n") == 2 and not b.card.starts)
	check([line for line in cable.records if line.startswith((b"TIMING ", b"SIM "))] ==
		[b"TIMING PATH\n", b"TIMING FAST\n", b"SIM PROFILE grid=13 rim=89\n"])
	b.idle()
	print("PASS DEV-05 client, split reads, active timer ownership, 169 contacts and malformed reports", flush=True)


if __name__ == "__main__":
	check(len(sys.argv) == 1)
	raw, _, names = images(True, timed=True)
	verify(raw, names)
