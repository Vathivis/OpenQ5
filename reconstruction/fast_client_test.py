"""Check DEV-18 host transcripts without a serial driver or a board image."""
from collections import deque
from hashlib import sha256
from pathlib import Path
from struct import pack_into
from unittest.mock import patch
from zlib import crc32

from bench_client import CLEAR, Session, UpdateError, require
from center_client_test import Contact, phases
from grid_client_test import survey, ten_rows
from probe_client import ACTIVE, observe
from repeat_client_test import center_rows
import usb_client as usb


RELEASE = "dev-18"
IDENTITY = "FIRMWARE_NAME:OpenQ5 F103 DEV-18"
FAST_LEVEL = "FAST US SEEK:119/75565 LEVEL:100/62500 MAX:924"
FAST_SEEK = "FAST US SEEK:119/75565 LEVEL:0/0 MAX:924"
FAST_NONE = "FAST US SEEK:0/0 LEVEL:0/0 MAX:0"


class FastBench(Contact):
	def __init__(self, action, rows, fail="", *, running=RELEASE):
		super().__init__(fail, release=running)
		self.action, self.rows = action, rows

	def send(self, line):
		if line == "BENCH "+self.action.upper():
			self.actions.append(line)
			if self.action != "sense":
				self.start()
			self.input.extendleft((row+"\r\n").encode("ascii") for row in reversed(self.rows))
		elif line == "M119":
			require(not self.input, "Unexpected switch query")
			self.final = bool(self.resets)
			rows = list(CLEAR)
			if self.fail == "switch" or (self.final and self.fail == "last-switch"):
				rows[0] = "X     PA15  HIGH  ACTIVE"
			self.input.extend((row+"\r\n").encode("ascii") for row in rows+["ok"])
		else:
			super().send(line)

	def session(self):
		return Session(self, release=RELEASE, clock=lambda: self.now, pause=self.advance,
			report=lambda *args: self.reports.append(" ".join(map(str, args))))

	def run(self):
		return self.session().run(self.action)


def refused(call, text=""):
	try:
		call()
	except (UpdateError, TimeoutError) as error:
		require(text in str(error), f"Unexpected error: {error}")
	else:
		raise AssertionError("Accepted an invalid DEV-18 operation")


def no_contacts(wire, *, started=True, error=""):
	refused(wire.run, error)
	require(wire.actions == (["BENCH "+wire.action.upper()] if started else []), "Unexpected bench action")
	require(wire.timeout == .25, "Serial timeout not restored")
	require(not any(row.startswith(("Center contact", "Fast contact", "CENTER ", "Verified ", "ROW "))
		for row in wire.reports), "Unverified measurement was reported")


def motion_rows(rows, value=525, fast=FAST_LEVEL):
	rows = rows.copy()
	rows[-2] = rows[-2].replace("MAXUS 2901", f"MAXUS {value}")
	rows.insert(len(rows)-2, fast)
	return rows


def reference_rows():
	return center_rows()[:11]+[
		"WINDOWS 18805 SINGLE 301 MAXUS 2901 D10 34 GUARD OK", "DONE GROUPS 18790 LOCKED RESET"]


def bench_reports():
	values = tuple(1440+(i*53)%201 for i in range(100))
	grid = motion_rows(ten_rows(values, 1410), fast="FAST US SEEK:119/75565 LEVEL:40953/26046108 MAX:924")
	center = motion_rows(center_rows(extra=24))
	for action, rows in (("center", center), ("grid", grid)):
		wire = FastBench(action, rows)
		result = wire.run()
		require(wire.final and not wire.input and wire.resets == 1, "Missing restart validation")
		require(wire.actions == ["BENCH "+action.upper()] and wire.timeout == .25, "Bench action repeated")
		require(wire.reports.count(rows[-3]) == 1, "Expected one validated raw fast step report")
		if action == "grid":
			require(result == values and [row for row in wire.reports if row.startswith("ROW ")] == rows[12:22],
				"Wrong grid heights or row order")
		else:
			require(center[11] in wire.reports and any(row.startswith("Center contact at Z 19.3250 mm")
				for row in wire.reports), "Did not report the second center height")
		for i in range(6, len(rows)):
			no_contacts(FastBench(action, rows[:i]+rows[i+1:]))
			no_contacts(FastBench(action, rows[:i+1]+rows[i:]))
		for fail in ("trial", "power", "switch", "flag", "profile", "polarity", "no-contact", "held", "boot-held"):
			no_contacts(FastBench(action, rows, fail), started=False)
		for fail in ("unlock", "wrong-id", "changed", "last-switch", "hot", "late-CHECK?"):
			no_contacts(FastBench(action, rows, fail))
		for prior in ("dev-15", "dev-16", "dev-17"):
			no_contacts(FastBench(action, rows, running=prior), started=False)
	no_contacts(FastBench("center", center[:6]+phases()))
	no_contacts(FastBench("center", motion_rows(center_rows(1540, 1561))))
	no_contacts(FastBench("center", motion_rows(center_rows(extra=25))))
	no_contacts(FastBench("grid", grid[:6]+survey()))
	no_contacts(FastBench("grid", motion_rows(ten_rows(values, 1411))))
	bad = grid.copy()
	bad[6] = bad[6].replace("17642", "17643")
	no_contacts(FastBench("grid", bad))
	print("PASS DEV-18 paired center and 100-point grid, missing and repeated lines, prior identities and lock faults")


def qualification():
	scan = "WINDOWS 160 SINGLE 8 MAXUS 525 D10 34 GUARD OK"
	done = "DONE TIMER 0 LOCKED RESET"
	watch = ["CHECKING LOCKED", scan, done]
	wire = FastBench("watch", watch)
	wire.run()
	require(wire.resets == 1 and scan in wire.reports, "Watch passed without verifying its scan and restart")
	for bad in (watch[:1]+watch[2:], watch[:2]+watch[1:], [watch[0], done, scan],
			[watch[0], scan.replace("GUARD OK", "GUARD TIMER"), done],
			[watch[0], scan.replace("MAXUS 525", "MAXUS 526"), done]):
		no_contacts(FastBench("watch", bad))
	refused(lambda: FastBench("watch", watch, "unlock").run(), "Missing output locks")
	for action, rows, fast in (("reference", reference_rows(), FAST_SEEK), ("center", center_rows(), FAST_LEVEL),
			("grid", ten_rows((1546,)*100), FAST_LEVEL)):
		wire = FastBench(action, motion_rows(rows, fast=fast))
		wire.run()
		require(wire.final and wire.resets == 1, "Missing restart after fast scan")
		no_contacts(FastBench(action, motion_rows(rows, 526, fast)), error="Cold input check outside limits")
	wire = FastBench("sense", ["CHECKING LOCKED", "SAMPLING LOCKED", scan.replace("MAXUS 525", "MAXUS 3999"), "ok"])
	wire.run()
	require(wire.resets == 0 and not wire.input, "Slow SENSE report changed")
	print("PASS DEV-18 WATCH and motion reject MAXUS above 525; SENSE accepts its original range")


def fast_intervals():
	for fast in (FAST_NONE, "FAST US SEEK:1/625 LEVEL:0/0 MAX:625",
			"FAST US SEEK:1/625 LEVEL:2/1550 MAX:925"):
		wire = FastBench("center", motion_rows(center_rows(), fast=fast))
		wire.run()
		require(wire.reports.count(fast) == 1, "Valid fast step report was not logged")
	for fast in (" "+FAST_LEVEL, FAST_LEVEL+" ", FAST_LEVEL+" EXTRA", FAST_LEVEL.replace("119", "+119"),
			FAST_LEVEL.replace("LEVEL:", "SEEK:")):
		wire = FastBench("center", motion_rows(center_rows(), fast=fast))
		no_contacts(wire, error="Missing or malformed fast step report")
		require(fast not in wire.reports and wire.final, "Malformed timing was displayed or skipped the restart check")
	for pairs, error in (
			("0/0 LEVEL:0/0 MAX:1", "maximum with no intervals"),
			("0/625 LEVEL:0/0 MAX:625", "total outside limits"),
			("1/0 LEVEL:0/0 MAX:625", "total outside limits"),
			("2/1249 LEVEL:1/1000 MAX:1000", "total outside limits"),
			("2/1251 LEVEL:0/0 MAX:625", "total outside limits"),
			("2/1250 LEVEL:1/625 MAX:626", "maximum is unsupported"),
			("17642/11026250 LEVEL:0/0 MAX:625", "count exceeds"),
			("0/0 LEVEL:30592/19120000 MAX:625", "count exceeds")):
		fast = "FAST US SEEK:"+pairs
		wire = FastBench("center", motion_rows(center_rows(), fast=fast))
		no_contacts(wire, error=error)
		require(fast not in wire.reports, "Invalid timing was displayed")
	no_contacts(FastBench("reference", motion_rows(reference_rows())), error="count exceeds")
	print("PASS fast step syntax, interval count bounds, totals and maximum support")


def aborted_motion():
	setup = center_rows()[:11]
	for action, summary, groups in (("reference", [], 18790), ("center", ["CENTER DOWN:1 UP:0 FIRST:0 Z:0"], 18791),
			("grid", ["GRID IN:1 XY:0 DOWN:0 UP:0 OUT:0 COUNT:0"], 18791)):
		guard = f"WINDOWS {groups+15} SINGLE 0 MAXUS 525 D10 0 GUARD INPUT"
		end = f"ABORT GROUPS {groups} LOCKED RESET"
		rows = [*setup, *summary, FAST_SEEK, guard, end]
		wire = FastBench(action, rows)
		no_contacts(wire, error="Motion stopped")
		require(wire.final and FAST_SEEK in wire.reports and guard in wire.reports and end in wire.reports,
			"Missing locked abort diagnostics")
		wire = FastBench(action, [*rows[:-3], "FAST BAD", guard, end])
		no_contacts(wire, error="Missing or malformed fast step report")
		require(wire.final and "FAST BAD" not in wire.reports and guard in wire.reports and end in wire.reports,
			"A malformed fast step report suppressed the abort diagnostics")
	print("PASS aborted REFERENCE, CENTER and GRID log their guard and lock reports without partial heights")


class HandProbe(FastBench):
	def __init__(self, fail=""):
		super().__init__(None, (), fail)
		self.scans = 0

	def send(self, line):
		require(line in ("M105", "M119", "SWITCHES?"), "Unexpected probe command")
		if line == "M105":
			return Contact.send(self, line)
		if line == "M119":
			self.scans += 1
			rows = list(CLEAR)
			if self.scans == 2:
				rows[-1] = "PROBE PA11  HIGH  ACTIVE" if self.fail == "polarity" else ACTIVE
		else:
			hits, releases = 4+int(self.scans >= 2), 4+int(self.scans >= 3)
			if self.fail == "repeated" and self.scans >= 3:
				hits += 1
			state = "ACTIVE" if self.scans == 2 else "OPEN"
			rows = [f"{axis} OPEN HITS 0  RELEASES 0" for axis in "XYZ"]
			rows.append(f"PROBE {state} HITS {hits}  RELEASES {releases}")
		self.input.extend((row+"\r\n").encode("ascii") for row in rows+["ok"])


def hand_probe():
	wire = HandProbe()
	require(observe(wire.session()) == (5, 5) and wire.scans == 4, "Missing a full manual contact")
	for fail in ("polarity", "repeated", "trial", "power"):
		wire = HandProbe(fail)
		refused(lambda: observe(wire.session()))
		require(not wire.actions and not wire.pulses and not wire.resets, "Probe observer drove an output")
	print("PASS DEV-18 read-only hand press and release; rejects polarity, extra contacts, trial and power")


def fake_pair():
	# Synthetic slot vectors exercise the real PC allowlist and transport.
	# This pair exists only inside this process and has no physical use.
	slots = {}
	for slot, base in usb.BASE.items():
		data = bytearray(516)
		vectors = [0x2000f690]+[base+513]*75+[0x31513546, base]
		for reserved in (7, 8, 9, 10, 13):
			vectors[reserved] = 0
		pack_into("<78I", data, 0, *vectors)
		slots[slot] = bytes(data)
	meta = usb.Release(IDENTITY, Path("synthetic-dev18.zip"),
		{slot: sha256(data).hexdigest() for slot, data in slots.items()}, 516,
		{slot: crc32(data) for slot, data in slots.items()})
	return slots, meta


def image(release, slot, seq):
	meta = usb.RELEASES[release]
	return usb.Image(slot, seq, meta.length, meta.crcs[slot])


def status(mode, item, state="OK"):
	return f"OQ5/1 {mode} {item.slot} {item.sequence:08X} {item.length:08X} {item.crc:08X} {state}"


class Monitor:
	def __init__(self, transcript):
		self.pending = deque(transcript)

	def request(self, line, *, transition=False):
		if not self.pending:
			raise AssertionError(f"Unexpected updater command: {line[:10]}")
		expected, response = self.pending.popleft()
		if line != expected or transition != (line.startswith("!T") or line in ("Q5ENTER", "Q5RUN")):
			raise AssertionError(f"Wrong updater request: {line[:10]}")
		return response


def install_trace(slots, active, seq, *, from_boot=False):
	other = "B" if active == "A" else "A"
	source, target = image("dev-17", active, seq), image(RELEASE, other, seq+1)
	app, boot = status("APP", source), status("BOOT", source)
	trial = status("APP", target, "TRIAL")
	confirmed, restarting = status("APP", target), status("BOOT", target)
	prior = usb.RELEASES["dev-17"].identity
	installed = [("Q5?", boot)] if from_boot else [
		("Q5?", app), ("M115", prior), ("STATUS", usb.LOCKS), ("Q5ENTER", boot), ("Q5?", boot)]
	data = slots[other]
	for op, end in (("V", "CHECKED"), ("W", "STAGED")):
		installed.append((usb.packet(op+target.fields()), "OK "+op))
		for offset in range(0, len(data), 256):
			part = data[offset:offset+256]
			installed.append((usb.packet(f"D{offset:08X}"+part.hex().upper()), f"OK D {offset+len(part):08X}"))
		installed.append((usb.packet("F"+target.fields()), f"{end} {target.crc:08X}"))
		if op == "V":
			installed.append(("Q5?", boot))
	installed.extend([
		(usb.packet("T"+target.fields()), trial), ("Q5?", trial), ("M115", IDENTITY), ("STATUS", usb.LOCKS),
		("CHECK?", "READY LOCKED ADC:OK PANEL:OK"), (usb.packet("K"+target.fields()), "OK K"), ("Q5?", confirmed),
		("Q5ENTER", restarting), ("Q5?", restarting), ("Q5RUN", confirmed), ("Q5?", confirmed),
		("M115", IDENTITY), ("STATUS", usb.LOCKS),
	])
	return installed, source, target


def target_trial_failure(slots):
	trace, source, target = install_trace(slots, "A", 17)
	gate = trace.index(("CHECK?", "READY LOCKED ADC:OK PANEL:OK"))
	app, boot = status("APP", source), status("BOOT", source)
	prior = usb.RELEASES["dev-17"].identity
	wire = Monitor([*trace[:gate], ("CHECK?", "READY LOCKED ADC:OK PANEL:BAD"),
		("Q5?", status("APP", target, "TRIAL")), ("Q5ENTER", boot), ("Q5?", boot),
		("Q5RUN", app), ("Q5?", app), ("M115", prior), ("STATUS", usb.LOCKS)])
	refused(lambda: usb.update(wire, slots, install=True, release=RELEASE), "Previous application restarted and verified")
	require(not wire.pending, "Missing trial recovery checks")


def protected_upgrade(slots):
	for active, seq, from_boot in (("A", 17, False), ("B", 18, True)):
		trace, _, target = install_trace(slots, active, seq, from_boot=from_boot)
		wire = Monitor(trace)
		require(usb.update(wire, slots, install=True, release=RELEASE) == target and not wire.pending,
			"DEV-18 install did not verify RAM, the opposite slot, the trial and the final lock state")
	target_trial_failure(slots)
	source = image("dev-17", "A", 17)
	wire = Monitor([("Q5?", status("APP", source)), ("M115", usb.RELEASES["dev-16"].identity)])
	refused(lambda: usb.update(wire, slots, install=True, release=RELEASE), "Unexpected application identity")
	require(not wire.pending, "Previous application identity was not checked")
	for mode in ("APP", "BOOT"):
		for earlier in ("dev-14", "dev-15", "dev-16", RELEASE):
			wire = Monitor([("Q5?", status(mode, image(earlier, "A", 17)))])
			refused(lambda: usb.update(wire, slots, install=True, release=RELEASE), "requires confirmed DEV-17")
			require(not wire.pending, "The updater did not query the installed application")
		for seq, state in ((17, "TRIAL"), (0xffffffff, "OK")):
			wire = Monitor([("Q5?", status(mode, image("dev-17", "A", seq), state))])
			refused(lambda: usb.update(wire, slots, install=True, release=RELEASE), "Unconfirmed application")
	for data in (slots["A"][:-1]+b"\xff", slots["B"]):
		refused(lambda: usb.update(Monitor([]), {**slots, "A": data}, install=True, release=RELEASE))
	print("PASS DEV-18 opposite-slot update transcripts, refuses earlier or repeat sources and invalid candidates")


def verify():
	slots, meta = fake_pair()
	build = usb.RELEASES.get(RELEASE)
	if build is None:
		refused(lambda: usb.update(Monitor([]), slots, install=True, release=RELEASE), "Unknown release")
	else:
		require(build.identity == IDENTITY, "Unexpected published DEV-18 identity")
	with patch.dict(usb.RELEASES, {RELEASE: meta}):
		bench_reports()
		qualification()
		fast_intervals()
		aborted_motion()
		hand_probe()
		protected_upgrade(slots)


if __name__ == "__main__":
	verify()
