# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Exercise probe observation without a physical printer or a serial driver."""
from unittest.mock import patch

from bench_client import Session
from bench_client_test import Transport
from diagnostic_f103 import check
from firmware_f103 import images
import probe_client as probe
import reference_test as ref
from two_pass_test import Prehome, PrehomeBoard
from usb_client import validate
from usb_test import Cable, rejected

READS = {q.encode()+b"\n" for q in ("Q5?", "M115", "STATUS", "CHECK?", "M105", "M119", "SWITCHES?")}


def linked(raw, slots, names, slot, late=None):
	# Send the real ARM switch and history responses through SerialLink.
	if slot == "B":
		raw = ref.slot_b(raw, slots[slot])
	with patch.object(ref.board, "IDENTITY", PrehomeBoard.identity):
		b = Prehome(raw, names, "LOWER", "noise").boot(slot)
	b.sensors.inputs.update({10: 3944, 11: 3936})
	wire = Cable(b)
	phases = []
	def tick(mask):
		b.contacts = mask
		b.tick_us()

	# One old contact is evidence from a different test. Ignore an
	# isolated sample, then require a fresh, stable contact and release.
	for mask in (8, 8, 0, 0):
		tick(mask)
	masks = [8, 0, 0, 8, 8, 8, 0, 0]
	def pause(seconds):
		check(seconds == 0.1)
		tick(masks.pop(0))

	class Observer(Session):
		def query(self, command):
			reply = super().query(command)
			# Only introduce the change after the accepted press.
			if len(phases) == 2:
				if command == "M105":
					for mask in {"probe": (8, 8, 0, 0), "tower": (1, 1, 0, 0)}.get(late, ()):
						tick(mask)
				if command == "M119" and late == "raw" and not masks and reply == probe.CLEAR:
					# PA11 goes low before the history read. The first
					# sample cannot change the filtered count yet.
					tick(8)
			return reply

	session = Observer(wire.client(), release="dev-14", pause=pause, report=phases.append)
	if late:
		message = rejected(probe.observe, session)
		check("final check" in message and len(phases) == 2, message)
	else:
		check(probe.observe(session) == (2, 2))
		check(len(phases) == 3 and not b.contacts)
		check(wire.records[-2:] == [b"SWITCHES?\n", b"M119\n"])
	check(set(wire.records) == READS and not wire.pending)
	check(not b.watch and not b.enabled and not b.edges and not b.heat)
	check(not b.program and not b.erase and not b.card.starts and not b.bus.starts)
	b.guard.check_idle()
	print("PASS", slot, "late "+late+" refused" if late else "fresh contact after bounce", flush=True)


class Inputs(Transport):
	def __init__(self, fail):
		super().__init__(fail, release="dev-14")
		self.scans = 0

	def send(self, line):
		check(line in ("M105", "M119", "SWITCHES?"))
		if line == "M105":
			return super().send(line)
		if line == "M119":
			self.scans += 1
		n, fail = self.scans, self.fail
		down = n == 2 or fail == "held"
		if line == "M119":
			rows = list(probe.CLEAR)
			if down:
				rows[-1] = probe.ACTIVE
			if fail == "inverted":
				rows[-1] = "PROBE PA11  HIGH  ACTIVE"
			if fail == "missed":
				rows[-1] = probe.CLEAR[-1]
			if fail == "tower" and n == 2:
				rows[0] = "X     PA15  HIGH  ACTIVE"
		else:
			rows = [axis+" OPEN HITS 1  RELEASES 1" for axis in "XYZ"]
			hits, releases = 4+int(n >= 2), 4+int(n >= 3)
			if fail == "stale" or (fail == "reset" and n == 2):
				hits = releases = 4 if fail == "stale" else 0
				down = False
			if fail == "extra" and n == 3:
				hits = releases = 6
			if fail == "other" and n == 3:
				rows[1] = "Y OPEN HITS 2  RELEASES 2"
			if fail == "timeout":
				hits, releases, down = 5, 4, True
				if n == 1:
					hits, down = 4, False
			state = "ACTIVE" if down else "OPEN"
			rows.append(f"PROBE {state} HITS {hits}  RELEASES {releases}")
			if fail == "truncated":
				rows.pop()
		self.input.extend((row+"\r\n").encode() for row in rows+["ok"])


def faults(release="dev-14"):
	for fail in ("", "power", "trial", "stop", "held", "tower", "other", "inverted", "extra", "reset",
			"missed", "truncated", "stale", "timeout"):
		wire = Inputs(fail)
		wire.release = release
		session = Session(wire, release=release, clock=lambda: wire.now, pause=wire.advance, report=lambda *_: None)
		if fail:
			rejected(probe.observe, session)
		else:
			check(probe.observe(session) == (5, 5))
		check(not wire.actions and not wire.pulses and not wire.resets)
	print("PASS 13 refused input traces and one complete trace without a bench request", flush=True)


def verify(raw, slots, names):
	faults()
	for slot in ("A", "B"):
		validate(slot, slots[slot], "dev-14")
		for late in (None, "probe", "tower", "raw"):
			linked(raw, slots, names, slot, late)


if __name__ == "__main__":
	verify(*images(True, revision=14))
