# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Exercise DEV-20 report and profile rules with scripted replies only."""
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from bench_client import CENTER_SETTINGS, Session, check_reference, check_relaxed_scan, require
from edge_client_test import BASELINE, OBSERVED, EdgeBench, seek_rows
from fast_client_test import FAST_SEEK, FastBench, fake_pair, no_contacts, refused
import usb_client as usb


RELEASE = "dev-20"
IDENTITY = "FIRMWARE_NAME:OpenQ5 F103 DEV-20"
STOCK_TRIMS = (26, 18, 0)
CUSTOM_TRIMS = (0, 23, 40)


class RelaxedBench(EdgeBench):
	def __init__(self, action, rows, *, trims=STOCK_TRIMS, stock=True, **kwargs):
		super().__init__(action, rows, running=RELEASE, **kwargs)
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
		return Session(self, release=RELEASE, clock=lambda: self.now, pause=self.advance,
			report=lambda *args: self.reports.append(" ".join(map(str, args))))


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


def parse_motion(rows, *, action="reference", trims=STOCK_TRIMS, limit=BASELINE, edge_profile=True):
	return check_reference([*rows[6:-3], rows[-2]], rows[-1], trims, RELEASE, limit=limit,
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


def geometry():
	for first, caps in ((14000, (25343, 25366, 25386)), (10000, (21589, 21612, 21632)),
			(1, (17642, 17642, 17642))):
		for axis, cap in enumerate(caps):
			seek = [first]*3
			seek[axis] = cap
			parse_motion(motion("reference", seek, trims=CUSTOM_TRIMS), trims=CUSTOM_TRIMS)
			seek[axis] += 1
			refused(lambda: parse_motion(motion("reference", seek, trims=CUSTOM_TRIMS), trims=CUSTOM_TRIMS),
				"First approach exceeds a tower limit")
	refused(lambda: parse_motion(motion("reference"), edge_profile=False), "First contact outside saved limit")
	refused(lambda: parse_motion(motion("reference"), limit=BASELINE+1), "Wrong probe travel profile")
	for trims in ((1, 23, 40), (0, 1, 41), (0, -1, 20)):
		refused(lambda: parse_motion(motion("reference", trims=trims), trims=trims), "Invalid endstop trims")
	for action, maximum in (("reference", 26), ("center", 40), ("grid", 1426)):
		parse_motion(motion(action, extra=maximum), action=action)
		refused(lambda: parse_motion(motion(action, extra=maximum+1), action=action), "Invalid repeat settling interval")
	print("PASS trim-adjusted geometry, Z-axis base, saved-limit fallback and the new homing allowance")


def sessions():
	for action, trims in (("reference", CUSTOM_TRIMS), ("center", CUSTOM_TRIMS), ("grid", STOCK_TRIMS)):
		rows = motion(action, trims=trims, late=9, lag=2500)
		wire = RelaxedBench(action, rows, trims=trims, cold=(23.9, 18.8))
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
					no_contacts(RelaxedBench(action, damaged))
			damaged = rows.copy()
			damaged[-2] = damaged[-2].replace("LAGUS 2500", "LAGUS 2501")
			no_contacts(RelaxedBench(action, damaged), error="Tick timing outside limits")
		if action in ("grid", "center"):
			no_contacts(RelaxedBench(action, rows, trims=trims, cold=(23.9, 18.8), after=(32.1, 18.8)),
				error="Check temperatures after contact")
	no_contacts(RelaxedBench("grid", motion("grid"), trims=CUSTOM_TRIMS), started=False, error="Unexpected probe profile")
	for action in ("reference", "center", "grid"):
		wire = RelaxedBench(action, motion(action))
		wire.settings[5] = "STEPS/MM XYZE 80.000 80.000 80.000 415.000"
		session = wire.session()
		session.run(action)
		require(session.edge_profile and wire.resets == 1, "Extruder calibration changed tower limits")
	wire = RelaxedBench("center", motion("center", (1200, 900, 600)))
	wire.settings[9] = "ROD 214.100 RADIUS 106.900 PRINTABLE 104.000 LIFT 0.000"
	session = wire.session()
	session.run("center")
	require(not session.edge_profile and wire.resets == 1, "Vertical center check used extended travel")
	for index, value in ((5, "STEPS/MM XYZE 82.000 80.000 80.000 415.000"),
			(8, "PROBE XYZ 0.000 0.000 20.000"),
			(9, "ROD 214.100 RADIUS 106.900 PRINTABLE 104.000 LIFT 0.000")):
		wire = RelaxedBench("grid", motion("grid"))
		wire.settings[index] = value
		no_contacts(wire, started=False, error="Unexpected probe profile")
	for action in ("center", "grid"):
		no_contacts(RelaxedBench(action, motion(action), stock=False), started=False, error="Unexpected probe profile")
	ordinary = RelaxedBench("reference", motion("reference", (17760, 17000, 16000), trims=CUSTOM_TRIMS),
		trims=CUSTOM_TRIMS, stock=False, fail="no-contact")
	session = ordinary.session()
	session.run("reference")
	require(session.seek_limit == 17760 and not session.edge_profile and ordinary.resets == 1,
		"Alternate homing profile did not use only its saved normal limit")
	no_contacts(RelaxedBench("reference", motion("reference", trims=CUSTOM_TRIMS), trims=CUSTOM_TRIMS, stock=False),
		error="First contact outside saved limit")
	for action, rows in (("watch", ["CHECKING LOCKED", scan(), "DONE TIMER 0 LOCKED RESET"]),
			("sense", ["CHECKING LOCKED", "SAMPLING LOCKED", scan(elapsed=3999, slow=0), "ok"])):
		wire = RelaxedBench(action, rows)
		wire.run()
		require(wire.actions == ["BENCH "+action.upper()] and wire.resets == int(action == "watch"),
			"Wrong locked scan sequence")
		no_contacts(FastBench(action, rows), error="Cold input check failed or incomplete")
	rows = motion("grid")
	guard = scan(windows=19000, guard="ADC RAIL")
	end = "ABORT GROUPS 18791 LOCKED RESET"
	partial = [*rows[:11], "GRID IN:1 XY:0 DOWN:0 UP:0 OUT:0 COUNT:0", FAST_SEEK, guard, end]
	wire = RelaxedBench("grid", partial)
	no_contacts(wire, error="Motion stopped")
	require(guard in wire.reports and end in wire.reports, "Lost the guard or locked abort report")
	print("PASS DEV-20 profiles, restart checks, warning-only success and all-or-nothing grids")


def verify():
	timing()
	geometry()
	_, meta = fake_pair()
	with patch.dict(usb.RELEASES, {RELEASE: replace(meta, identity=IDENTITY, path=Path("synthetic-dev20.zip"))}):
		sessions()


if __name__ == "__main__":
	verify()
