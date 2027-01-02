# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Exercise the shared DEV-20 through DEV-29 bench rules with scripted replies only."""
from dataclasses import replace
from functools import partial
from pathlib import Path
from unittest.mock import patch

from bench_client import (CENTER_SETTINGS, LONG_PANEL_RELEASES, WATCH_CLOCK, WATCH_CLOCK_RELEASES, Session,
	check_reference, check_relaxed_scan, require)
from edge_client_test import BASELINE, OBSERVED, EdgeBench, seek_rows
from fast_client_test import FAST_SEEK, FastBench, HandProbe, fake_pair, no_contacts, refused
from probe_client import observe
import usb_client as usb


RELEASE = "dev-20"
STOCK_TRIMS = (26, 18, 0)
CUSTOM_TRIMS = (0, 23, 40)


class RelaxedBench(EdgeBench):
	def __init__(self, action, rows, *, release=RELEASE, trims=STOCK_TRIMS, stock=True, **kwargs):
		super().__init__(action, rows, running=release, **kwargs)
		self.settings = list(CENTER_SETTINGS)
		self.settings[-1] = "ENDSTOP STEPS XYZ " + " ".join(map(str, trims))
		if not stock:
			self.settings[6] = "LENGTH XYZ 105.000 105.000 220.000"

	def send(self, line):
		if line == "SETTINGS?":
			require(not self.input, "Settings query during a report")
			rows = ["EEPROM CHECKING", "EEPROM 16 CHECKSUM OK READ ONLY", *self.settings, "ok"]
			self.input.extend((row+"\r\n").encode("ascii") for row in rows)
		else:
			super().send(line)

	def session(self):
		return Session(self, release=self.release, clock=lambda: self.now, pause=self.advance,
			report=lambda *args: self.reports.append(" ".join(map(str, args))))


class PanelWait(RelaxedBench):
	def __init__(self, release, delay, outcome):
		super().__init__("reference", motion("reference"), release=release)
		self.delay, self.outcome = delay, outcome

	def send(self, line):
		if line != "BENCH REFERENCE":
			return super().send(line)
		require(not self.input, "Unexpected phase request while the panel is waiting")
		self.actions.append(line)
		tail = []
		if self.outcome == "start":
			self.start()
			tail = self.rows[3:]
		elif self.outcome == "refuse":
			tail = ["Error:Bench blocked PANEL TIMEOUT"]
		elif self.outcome == "cancel":
			tail = ["Error:Bench blocked PANEL CANCEL"]
		head = [row.encode("ascii")+b"\r\n" for row in self.rows[:3]]
		quiet = [b""]*round(self.delay/self.timeout)
		self.input.extendleft(reversed([*head, *quiet, *(row.encode("ascii")+b"\r\n" for row in tail)]))


def scan(*, windows=160, single=8, elapsed=1250, diff=200, slow=1, late=0, lag=0, guard="OK"):
	return (f"WINDOWS {windows} SINGLE {single} MAXUS {elapsed} D10 {diff} SLOW {slow} LATE {late} "
		f"LAGUS {lag} GUARD {guard}")


def motion(action, seek=OBSERVED, *, trims=STOCK_TRIMS, extra=0, **scan_fields):
	rows = seek_rows(action, seek)
	x, y, z = (160+n for n in trims)
	rows[9] = f"ALIGN X:{x} Y:{y} Z:{z}"
	trim_steps = max(trims)-max(STOCK_TRIMS)
	windows = int(rows[-2].split()[1])+trim_steps+extra
	groups = int(rows[-1].split()[2])+trim_steps
	rows[-2] = scan(windows=windows, **scan_fields)
	rows[-1] = f"DONE GROUPS {groups} LOCKED RESET"
	return rows


def parse_motion(rows, *, release=RELEASE, action="reference", trims=STOCK_TRIMS, limit=BASELINE, edge_profile=True):
	return check_reference([*rows[6:-3], rows[-2]], rows[-1], trims, release, limit=limit,
		center=action == "center", grid=action == "grid", edge_profile=edge_profile)


def timing():
	warnings = []
	check_relaxed_scan(scan(elapsed=525, slow=0), fast=True, report=warnings.append)
	require(not warnings, "An on-time scan produced a warning")
	for elapsed, slow in ((526, 1), (1250, 160)):
		check_relaxed_scan(scan(elapsed=elapsed, slow=slow), fast=True, report=warnings.append)
	check_relaxed_scan(scan(elapsed=525, slow=0, late=160, lag=2500), fast=True, motion=True, report=warnings.append)
	check_relaxed_scan(scan(elapsed=525, slow=0, late=0, lag=100), fast=True, motion=True, report=warnings.append)
	require(len(warnings) == 3 and "160 late ticks" in warnings[-1], "Missing expected timing warnings")
	for row, error in (
			(scan(windows=159), "failed or incomplete"), (scan(single=161), "outside limits"),
			(scan(elapsed=1251), "outside limits"), (scan(elapsed=0, slow=0), "outside limits"),
			(scan(elapsed=525), "slow scan count"), (scan(slow=161), "slow scan count"),
			(scan(slow=0), "slow scan count"), (scan(lag=1), "without motion"),
			(scan(late=1, lag=1), "without motion"), (scan(guard="ADC TIMEOUT"), "ADC TIMEOUT"),
			(scan()+" ", "guard failed"), (scan().replace(" SLOW 1", ""), "failed or incomplete")):
		refused(lambda: check_relaxed_scan(row, fast=True), error)
	for late, lag in ((0, 1000), (1, 626)):
		check_relaxed_scan(scan(late=late, lag=lag), fast=True, motion=True)
	for row in (scan(late=1, lag=0), scan(late=1, lag=625), scan(late=0, lag=1001),
			scan(late=0, lag=2500), scan(late=161, lag=2500), scan(late=1, lag=2501)):
		refused(lambda: check_relaxed_scan(row, fast=True, motion=True), "Tick timing outside limits")
	check_relaxed_scan(scan(elapsed=3999, slow=0))
	refused(lambda: check_relaxed_scan(scan(elapsed=4000, slow=0)), "outside limits")
	refused(lambda: check_relaxed_scan(scan(elapsed=3999, slow=1)), "slow scan count")
	print("PASS fast and normal scan limits, timing warnings and malformed reports")


def geometry(release=RELEASE):
	parse = partial(parse_motion, release=release)
	for first, caps in ((14000, (25343, 25366, 25386)), (10000, (21589, 21612, 21632)),
			(1, (17642, 17642, 17642))):
		for axis, cap in enumerate(caps):
			seek = [first]*3
			seek[axis] = cap
			parse(motion("reference", seek, trims=CUSTOM_TRIMS), trims=CUSTOM_TRIMS)
			seek[axis] += 1
			refused(lambda: parse(motion("reference", seek, trims=CUSTOM_TRIMS), trims=CUSTOM_TRIMS),
				"First approach exceeds a tower limit")
	refused(lambda: parse(motion("reference"), edge_profile=False), "First contact outside saved limit")
	refused(lambda: parse(motion("reference"), limit=BASELINE+1), "Wrong probe travel profile")
	for trims in ((1, 23, 40), (0, 1, 41), (0, -1, 20)):
		refused(lambda: parse(motion("reference", trims=trims), trims=trims), "Invalid endstop trims")
	for action, maximum in (("reference", 26), ("center", 40), ("grid", 1426)):
		parse(motion(action, extra=maximum), action=action)
		refused(lambda: parse(motion(action, extra=maximum+1), action=action), "Invalid repeat settling interval")
	print("PASS trim-adjusted geometry, Z-axis base, saved-limit fallback and the new homing allowance")


def sessions(release=RELEASE):
	bench = partial(RelaxedBench, release=release)
	for action, trims in (("reference", CUSTOM_TRIMS), ("center", CUSTOM_TRIMS), ("grid", STOCK_TRIMS)):
		rows = motion(action, trims=trims, late=9, lag=2500)
		wire = bench(action, rows, trims=trims, cold=(23.9, 18.8))
		session = wire.session()
		result = session.run(action)
		require(session.edge_profile and session.seek_limit == BASELINE and wire.resets == 1 and not wire.input,
			"Wrong edge profile or incomplete restart")
		require(rows[-2] in wire.reports and any(line.startswith("Timing warning.") for line in wire.reports),
			"Accepted warnings were not reported")
		if action == "grid":
			require(result == (1546,)*100, "Grid did not return all 100 heights")
			for i in (12, 17, 21, len(rows)-2):
				for damaged in (rows[:i]+rows[i+1:], rows[:i]+rows[i:i+1]+rows[i:]):
					no_contacts(bench(action, damaged))
			damaged = rows.copy()
			damaged[-2] = damaged[-2].replace("LAGUS 2500", "LAGUS 2501")
			no_contacts(bench(action, damaged), error="Tick timing outside limits")
		if action in ("grid", "center"):
			no_contacts(bench(action, rows, trims=trims, cold=(23.9, 18.8), after=(32.1, 18.8)),
				error="Check temperatures after contact")
	no_contacts(bench("grid", motion("grid"), trims=CUSTOM_TRIMS), started=False, error="Unexpected probe profile")
	for action in ("reference", "center", "grid"):
		wire = bench(action, motion(action))
		wire.settings[5] = "STEPS/MM XYZE 80.000 80.000 80.000 415.000"
		session = wire.session()
		session.run(action)
		require(session.edge_profile and wire.resets == 1, "Extruder calibration changed tower limits")
	wire = bench("center", motion("center", (1200, 900, 600)))
	wire.settings[9] = "ROD 214.100 RADIUS 106.900 PRINTABLE 104.000 LIFT 0.000"
	session = wire.session()
	session.run("center")
	require(not session.edge_profile and wire.resets == 1, "Vertical center check used extended travel")
	for index, value in ((5, "STEPS/MM XYZE 82.000 80.000 80.000 415.000"),
			(8, "PROBE XYZ 0.000 0.000 20.000"),
			(9, "ROD 214.100 RADIUS 106.900 PRINTABLE 104.000 LIFT 0.000")):
		wire = bench("grid", motion("grid"))
		wire.settings[index] = value
		no_contacts(wire, started=False, error="Unexpected probe profile")
	for action in ("center", "grid"):
		no_contacts(bench(action, motion(action), stock=False), started=False, error="Unexpected probe profile")
	ordinary = bench("reference", motion("reference", (17760, 17000, 16000), trims=CUSTOM_TRIMS),
		trims=CUSTOM_TRIMS, stock=False, fail="no-contact")
	session = ordinary.session()
	session.run("reference")
	require(session.seek_limit == 17760 and not session.edge_profile and ordinary.resets == 1,
		"Alternate homing profile did not use only its saved normal limit")
	no_contacts(bench("reference", motion("reference", trims=CUSTOM_TRIMS), trims=CUSTOM_TRIMS, stock=False),
		error="First contact outside saved limit")
	clock = [WATCH_CLOCK] if release in WATCH_CLOCK_RELEASES else []
	for action, rows in (("watch", ["CHECKING LOCKED", *clock, scan(), "DONE TIMER 0 LOCKED RESET"]),
			("sense", ["CHECKING LOCKED", "SAMPLING LOCKED", scan(elapsed=3999, slow=0), "ok"])):
		wire = bench(action, rows)
		wire.run()
		require(wire.actions == ["BENCH "+action.upper()] and wire.resets == int(action == "watch"),
			"Wrong locked scan sequence")
		no_contacts(FastBench(action, rows), error="Cold input check failed or incomplete")
	rows = motion("grid")
	guard = scan(windows=19000, guard="ADC RAIL")
	end = "ABORT GROUPS 18791 LOCKED RESET"
	partial_rows = [*rows[:11], "GRID IN:1 XY:0 DOWN:0 UP:0 OUT:0 COUNT:0", FAST_SEEK, guard, end]
	wire = bench("grid", partial_rows)
	no_contacts(wire, error="Motion stopped")
	require(guard in wire.reports and end in wire.reports, "Lost the guard or locked abort report")
	manual = HandProbe()
	manual.release = release
	session = Session(manual, release=release, clock=lambda: manual.now, pause=manual.advance, report=lambda *_: None)
	require(observe(session) == (5, 5) and not manual.actions and not manual.pulses, "Missing read-only hand press")
	print(f"PASS {release.upper()} profiles, restart checks, warning-only success and all-or-nothing grids")


def panel_window(release):
	approval_seconds = 60 if release in LONG_PANEL_RELEASES else 30
	approved = PanelWait(release, approval_seconds-.015, "start")
	approved.run()
	require(approved.actions == ["BENCH REFERENCE"] and approved.resets == 1 and not approved.input
		and approved.final and any(row.startswith("Before TOOL ") for row in approved.reports),
		"Late approval did not start and finish exactly one bench action")
	denied = PanelWait(release, approval_seconds, "refuse")
	no_contacts(denied, error="Error:Bench blocked PANEL TIMEOUT")
	require(not denied.resets and not denied.input and not any(row.startswith("Before TOOL ") for row in denied.reports),
		"Panel refusal started motion")
	silent = PanelWait(release, approval_seconds+3, "silent")
	no_contacts(silent, error="Missing or incomplete reply")
	require(not silent.resets and silent.input, "Silent panel wait exceeded the host deadline")
	for wire, duration in ((approved, approval_seconds), (denied, approval_seconds), (silent, approval_seconds+2)):
		require(wire.pulses and abs(wire.pulses[-1]-wire.pulses[0]-duration) <= .075,
			"Heartbeat did not cover the expected panel window")
		require(max(b-a for a, b in zip(wire.pulses, wire.pulses[1:])) < .1, "Panel heartbeat gap")
	print(f"PASS {release.upper()} late approval, {approval_seconds}s panel refusal and {approval_seconds+2}s host wait")


def verify(revision=20):
	require(revision in (20, 21, 22, 23, 24, 25, 26, 27, 28, 29), "Expected DEV-20 through DEV-29")
	release = f"dev-{revision}"
	identity = f"FIRMWARE_NAME:OpenQ5 F103 DEV-{revision}"
	timing()
	geometry(release)
	meta = usb.RELEASES.get(release)
	if meta is None:
		require(revision < 24, f"Missing pinned DEV-{revision} release")
		_, meta = fake_pair()
		meta = replace(meta, identity=identity, path=Path(f"synthetic-{release}.zip"))
	require(meta.identity == identity, "Wrong bench firmware identity")
	with patch.dict(usb.RELEASES, {release: meta}):
		sessions(release)
		panel_window(release)


if __name__ == "__main__":
	verify()
	verify(revision=21)
	verify(revision=22)
