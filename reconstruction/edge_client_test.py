# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Check DEV-19 bench and package boundaries with offline transcripts and fixtures."""
from dataclasses import replace
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

from bench_client import Session, check_reference, require
import controller_package as pkg
from fast_client_test import (FAST_LEVEL, FAST_SEEK, FastBench, HandProbe, Monitor, fake_pair, image, motion_rows,
	no_contacts, reference_rows, refused, status)
from fast_upgrade_test import ReachedGate, stopped
from grid_client_test import ten_rows
from probe_client import observe
from repeat_client_test import center_rows
import usb_client as usb


RELEASE = "dev-19"
IDENTITY = "FIRMWARE_NAME:OpenQ5 F103 DEV-19"
OBSERVED = (22617, 19006, 13763)
BASELINE = 17642


def temperature_reply(readings):
	tool, bed = readings
	return f"ok T:{tool:.1f} /0.0 B:{bed:.1f} /0.0 @:0 B@:0\r\n".encode("ascii")


class EdgeBench(FastBench):
	def __init__(self, action, rows, fail="", *, running=RELEASE, cold=None, after=None):
		super().__init__(action, rows, fail, running=running)
		self.readings = cold
		self.after = after if after is not None else cold

	def send(self, line):
		if line == "M105" and self.readings is not None:
			require(not self.input, "Temperature query while a report was pending")
			self.input.append(temperature_reply(self.after if self.resets else self.readings))
		else:
			super().send(line)

	def session(self):
		return Session(self, release=RELEASE, clock=lambda: self.now, pause=self.advance,
			report=lambda *args: self.reports.append(" ".join(map(str, args))))


def seek_rows(action, seek, *, elapsed=525):
	if action == "grid":
		rows = motion_rows(ten_rows((1546,)*100), elapsed, FAST_LEVEL)
	elif action == "center":
		rows = motion_rows(center_rows(), elapsed, FAST_LEVEL)
	else:
		rows = motion_rows(reference_rows(), elapsed, FAST_SEEK)
	x, y, z = seek
	rows[6] = f"SEEK X:{x} Y:{y} Z:{z}"
	added = max(seek)-BASELINE
	for index, field in ((-2, 1), (-1, 2)):
		parts = rows[index].split(" ")
		parts[field] = str(int(parts[field])+added)
		rows[index] = " ".join(parts)
	return rows


def geometry():
	def parse(seek, release=RELEASE, *, limit=BASELINE):
		rows = seek_rows("reference", seek)
		return check_reference([*rows[6:-3], rows[-2]], rows[-1], (26, 18, 0), release, limit=limit)

	parse(OBSERVED)
	refused(lambda: parse(OBSERVED, "dev-18"), "First contact outside saved limit")
	refused(lambda: parse(OBSERVED, limit=BASELINE+1), "Wrong probe travel profile")
	for first, limits in ((13763, (25369, 25361, 25346)), (10000, (21615, 21607, 21592)),
			(1, (17642, 17642, 17642))):
		for axis, cap in enumerate(limits):
			seek = [first]*3
			seek[axis] = cap
			parse(seek)
			seek[axis] += 1
			refused(lambda: parse(seek), "First approach exceeds a tower limit")
	parse((BASELINE, BASELINE, BASELINE))
	for seek in ((0, 100, 100), (BASELINE+1, BASELINE+1, BASELINE+1)):
		refused(lambda: parse(seek), "First contact outside saved limit")
	refused(lambda: parse((22617, 19006, 5000)), "First approach exceeds a tower limit")
	print("PASS observed edge start, all per-axis limit boundaries, baseline contact and prior-version refusal")


def bench():
	for action in ("reference", "center", "grid"):
		rows = seek_rows(action, OBSERVED)
		wire = EdgeBench(action, rows)
		session = wire.session()
		result = session.run(action)
		require(session.seek_limit == BASELINE and wire.reports.count(rows[-3]) == 1,
			"Wrong saved limit or missing fast step report")
		require(wire.actions == ["BENCH "+action.upper()] and wire.resets == 1 and wire.final and not wire.input,
			"Missing guarded restart")
		if action == "grid":
			require(result == (1546,)*100, "Wrong edge survey result")
		no_contacts(EdgeBench(action, rows, "profile"), started=False, error="Unexpected probe profile")
		no_contacts(EdgeBench(action, rows, running="dev-18"), started=False, error="Expected confirmed DEV-19")
		no_contacts(EdgeBench(action, seek_rows(action, (25370, 19006, 13763))), error="exceeds a tower limit")
		no_contacts(EdgeBench(action, seek_rows(action, OBSERVED, elapsed=526)), error="Cold input check outside limits")
		no_contacts(EdgeBench(action, [*rows[:-3], "FAST BAD", *rows[-2:]]), error="Missing or malformed fast step report")
		if action != "reference":
			no_contacts(EdgeBench(action, rows, "no-contact"), started=False, error="Press and release it once")
	watch = ["CHECKING LOCKED", "WINDOWS 160 SINGLE 8 MAXUS 525 D10 34 GUARD OK", "DONE TIMER 0 LOCKED RESET"]
	wire = EdgeBench("watch", watch)
	wire.run()
	require(wire.resets == 1 and watch[1] in wire.reports, "DEV-19 watch did not verify its fast scan")
	no_contacts(EdgeBench("watch", [watch[0], watch[1].replace("525", "526"), watch[2]]),
		error="Cold input check outside limits")
	wire = EdgeBench("sense", ["CHECKING LOCKED", "SAMPLING LOCKED", watch[1].replace("525", "3999"), "ok"])
	wire.run()
	require(wire.resets == 0 and not wire.input, "DEV-19 slow SENSE changed")
	legacy = FastBench("reference", seek_rows("reference", (17580, BASELINE, 264)), "profile", running="dev-18")
	legacy.run()
	require(legacy.resets == 1, "DEV-19 profile gate affected DEV-18 reference")
	manual = HandProbe()
	manual.release = RELEASE
	session = Session(manual, release=RELEASE, clock=lambda: manual.now, pause=manual.advance, report=lambda *_: None)
	require(observe(session) == (5, 5) and not manual.actions and not manual.pulses, "Missing read-only DEV-19 hand press")
	print("PASS exact stock profile, guarded edge reports, shared fast qualification and manual press requirements")


def cold_temperatures():
	unequal = (23.9, 18.8)
	for action in ("reference", "grid"):
		rows = seek_rows(action, OBSERVED)
		rows[-2] = rows[-2].replace("D10 34", "D10 51")
		wire = EdgeBench(action, rows, cold=unequal)
		result = wire.run()
		require(wire.resets == 1 and wire.final and rows[-2] in wire.reports,
			"DEV-19 rejected or suppressed the temperature telemetry")
		if action == "grid":
			require(result == (1546,)*100, "DEV-19 did not complete the cold grid")
			fault = [*rows[:-2], rows[-2].replace("GUARD OK", "GUARD ADC WINDOW"), rows[-1]]
			no_contacts(EdgeBench(action, fault, cold=unequal), error="Cold input check failed or incomplete")
		for extreme in ((32.1, 18.8), (23.9, 11.9)):
			no_contacts(EdgeBench(action, rows, cold=extreme), started=False, error="Start with a cold printer")
			if action == "grid":
				no_contacts(EdgeBench(action, rows, cold=unequal, after=extreme), error="Check temperatures after contact")
	scan = "WINDOWS 160 SINGLE 8 MAXUS 525 D10 51 GUARD OK"
	watch = ["CHECKING LOCKED", scan, "DONE TIMER 0 LOCKED RESET"]
	sense = ["CHECKING LOCKED", "SAMPLING LOCKED", scan.replace("525", "3999"), "ok"]
	for action, rows in (("watch", watch), ("sense", sense)):
		wire = EdgeBench(action, rows, cold=unequal)
		wire.run()
		require(wire.actions == ["BENCH "+action.upper()] and not wire.input, "Cold check did not finish")
		legacy = FastBench(action, rows)
		no_contacts(legacy, error="Cold input check outside limits")
	legacy = EdgeBench("reference", [], running="dev-18", cold=unequal)
	refused(lambda: Session(legacy, release="dev-18", clock=lambda: legacy.now, report=lambda *_: None).run("reference"),
		"Start with a cold printer")
	require(not legacy.actions, "Older firmware lost its preflight difference guard")

	class Probe(HandProbe):
		def send(self, line):
			if line == "M105":
				self.input.append(temperature_reply(unequal))
			else:
				super().send(line)

	probe = Probe()
	probe.release = RELEASE
	session = Session(probe, release=RELEASE, clock=lambda: probe.now, pause=probe.advance, report=lambda *_: None)
	require(observe(session) == (5, 5) and not probe.actions, "DEV-19 rejected the read-only cold hand press")
	print("PASS DEV-19 cold 5.1 C difference at preflight, WATCH/SENSE, reference and grid; retains absolute and earlier limits")


def upgrade(slots):
	source, target = image("dev-18", "B", 18), image(RELEASE, "A", 19)
	require(source == usb.Image("B", 18, 70404, 0x8cf6e07e), "Wrong confirmed DEV-18 B18 metadata")
	prior = usb.RELEASES["dev-18"].identity
	app, boot = status("APP", source), status("BOOT", source)
	trial = status("APP", target, "TRIAL")
	confirmed, restarting = status("APP", target), status("BOOT", target)
	trace = [("Q5?", app), ("M115", prior), ("STATUS", usb.LOCKS), ("Q5ENTER", boot), ("Q5?", boot)]
	data = slots["A"]
	for op, end in (("V", "CHECKED"), ("W", "STAGED")):
		trace.append((usb.packet(op+target.fields()), "OK "+op))
		for offset in range(0, len(data), 256):
			part = data[offset:offset+256]
			trace.append((usb.packet(f"D{offset:08X}"+part.hex().upper()), f"OK D {offset+len(part):08X}"))
		trace.append((usb.packet("F"+target.fields()), f"{end} {target.crc:08X}"))
		if op == "V":
			trace.append(("Q5?", boot))
	trace.extend([
		(usb.packet("T"+target.fields()), trial), ("Q5?", trial), ("M115", IDENTITY), ("STATUS", usb.LOCKS),
		("CHECK?", "READY LOCKED ADC:OK PANEL:OK"), (usb.packet("K"+target.fields()), "OK K"), ("Q5?", confirmed),
		("Q5ENTER", restarting), ("Q5?", restarting), ("Q5RUN", confirmed), ("Q5?", confirmed),
		("M115", IDENTITY), ("STATUS", usb.LOCKS),
	])
	wire = Monitor(trace)
	require(usb.update(wire, slots, install=True, release=RELEASE) == target and not wire.pending,
		"DEV-19 did not complete the guarded opposite-slot update")
	for mode in ("APP", "BOOT"):
		for installed in (image("dev-17", "A", 17), target):
			wire = Monitor([("Q5?", status(mode, installed))])
			refused(lambda: usb.update(wire, slots, install=True, release=RELEASE), "requires confirmed DEV-18")
			require(not wire.pending, "Missing initial status check")
		wire = Monitor([("Q5?", status(mode, source, "TRIAL"))])
		refused(lambda: usb.update(wire, slots, install=True, release=RELEASE), "Unconfirmed application")
	print("PASS synthetic DEV-18 B18 to DEV-19 A19 upgrade and refusal of wrong, trial or repeated source")


def package_gates(slots, meta):
	require(pkg.INSTALL_START[19] == ("B", 18) and pkg.previous(19) == 18, "Wrong DEV-19 source sequence")
	require(image("dev-17", "A", 17) == usb.Image("A", 17, 68104, 0xa12c1cbd), "Wrong DEV-17 A17 backup")
	old = {"A": b"prior A", "B": b"prior B"}
	backup = {"A": b"backup A", "B": b"backup B"}
	candidate = (b"candidate", slots, {"test": 0})
	fixtures = {18: (b"prior", old, {}), 17: (b"backup", backup, {}), 19: candidate}
	seen = []

	def build(rebuild=False, *, revision):
		seen.append((revision, rebuild))
		return fixtures[revision]

	def validate(slot, data, release):
		require(data == fixtures[int(release.split("-")[1])][1][slot], "Wrong pair selected")
		seen.append((release, slot))

	def board(image_input):
		require(image_input == candidate, "Wrong edge board fixture")
		seen.append("edge board")
		if fail_board:
			raise ReachedGate("edge board")

	def verify_upgrade(raw, pair, names, prior, fallback, *, revision):
		require(revision == 19 and (raw, pair, names) == candidate and prior == old and fallback == backup,
			"Wrong upgrade fixture")
		seen.append("upgrade")

	def before_archive(_entries):
		seen.append("archive")
		raise ReachedGate("archive")

	with (patch.dict(sys.modules, {"edge_board_test": SimpleNamespace(verify=board)}),
			patch.multiple(pkg, images=build, verify_upgrade=verify_upgrade, archive=before_archive),
			patch.object(usb, "validate", validate), patch.dict(usb.RELEASES)):
		usb.RELEASES.pop(RELEASE, None)
		stopped(lambda: pkg.package(revision=19), ValueError, "DEV-19 reviewed slot pins are missing")
		require(not seen, "Unpinned package reached a build or test")
		usb.RELEASES[RELEASE] = meta
		fail_board = True
		stopped(lambda: pkg.package(revision=19), ReachedGate, "edge board")
		require(seen == [(18, True), ("dev-18", "A"), ("dev-18", "B"), (17, True), ("dev-17", "A"),
			("dev-17", "B"), (19, True), (RELEASE, "A"), (RELEASE, "B"), (19, True), "edge board"], seen)
		seen.clear()
		fail_board = False
		stopped(lambda: pkg.package(revision=19), ReachedGate, "archive")
		require(seen[-4:] == ["edge board", "upgrade", (19, False), "archive"], "Package missed an offline gate")
	print("PASS package pins, exact source and backup, edge board gate and upgrade gate before any archive output")


def verify():
	geometry()
	slots, meta = fake_pair()
	meta = replace(meta, identity=IDENTITY, path=Path("synthetic-dev19.zip"))
	with patch.dict(usb.RELEASES, {RELEASE: meta}):
		bench()
		cold_temperatures()
		upgrade(slots)
	package_gates(slots, meta)


if __name__ == "__main__":
	verify()
