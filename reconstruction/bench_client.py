# /// script
# requires-python = ">=3.15"
# dependencies = ["pyserial==3.5"]
# ///
"""Status and single supervised checks for a selected OpenQ5 bench build."""
from argparse import ArgumentParser
from pathlib import Path
import re
import time

from bed_results import BedTrace

from grid_results import (GRIDS, PAIRED_PROBE_RELEASES, RINGS_RELEASES, RINGS_ROW_COUNT, RINGS_TOTAL,
	check_grid, inner_mean, save)
from hotend_results import BUDGET_SECONDS as NOZZLE_BUDGET_SECONDS, FEED_LIMITS, NozzleTrace
import usb_client as usb
from usb_client import UpdateError, require

TOOLS = ("timer", "lower", "nozzle", "bed")
GRID_ACTIONS = ("watch", "reference", "sense", "center", "grid")
SURVEY_ACTIONS = ("grid", "rings", "hotrings")
REFERENCE_ACTIONS = ("reference", "center", *SURVEY_ACTIONS)
ACTIONS = {"dev-03": TOOLS, "dev-07": ("watch", "descend"), "dev-08": ("watch", "descend", "sense"),
	**{f"dev-{v:02}": ("watch", "reference", "sense") for v in range(9, 15)},
	"dev-15": ("watch", "reference", "sense", "center"),
	**dict.fromkeys(GRIDS, GRID_ACTIONS), **dict.fromkeys(RINGS_RELEASES, (*GRID_ACTIONS, "rings", "dma"))}
HEATED_ACTIONS = ("checkbed", "hotrings")
ACTIONS["dev-25"] = (*ACTIONS["dev-25"], *HEATED_ACTIONS)
ACTIONS["dev-26"] = (*ACTIONS["dev-25"], "fancheck", "hotend")
ACTIONS["dev-27"] = (*ACTIONS["dev-26"], "feed")
ACTIONS["dev-28"] = ACTIONS["dev-27"]
ACTIONS["dev-29"] = (*ACTIONS["dev-28"], "feed10")
ACTIONS["dev-29c"] = (*ACTIONS["dev-29"], "clean")
CONTACT_BUILDS = ("dev-15", *GRIDS)
TWO_PASS = ("dev-13", "dev-14", *CONTACT_BUILDS)
CENTER_SETTINGS = (
	"DRIVE 3 SENSOR T:1 B:1 PROBE HIGH:0",
	"DIR INVERT XYZE 0 0 0 1",
	"ENABLE ON XYZE 0 0 0 0",
	"HOME DIR XYZ 1 1 1",
	"DUAL XYZ 0 0 0",
	"STEPS/MM XYZE 80.000 80.000 80.000 367.000",
	"LENGTH XYZ 105.000 105.000 218.529",
	"HOME MM/S XYZ 30.000 30.000 30.000",
	"PROBE XYZ 0.000 0.000 18.500",
	"ROD 214.100 RADIUS 106.900 PRINTABLE 105.000 LIFT 0.000",
	"ANGLE XYZ 210.000 330.000 90.000",
	"RADIUS TRIM XYZ 0.000 0.000 0.000",
	"ROD TRIM XYZ 0.000 0.000 0.000",
	"ENDSTOP STEPS XYZ 26 18 0",
)
SUCCESS = "COLD INPUTS OPEN SETTINGS OK SD OK"
WARM_SUCCESS = "INPUTS OPEN SETTINGS OK SD OK"
WARM_RELEASES = ("dev-28", "dev-29", "dev-29c")
WARM_NOZZLE_ACTIONS = ("hotend", "clean", *FEED_LIMITS)
WARM_ACTIONS = ("check", "sense", "watch", *WARM_NOZZLE_ACTIONS)
COLD = re.compile(r"ok T:(-?[0-9]+\.[0-9]) /0\.0 B:(-?[0-9]+\.[0-9]) /0\.0 @:0 B@:0")
START_TEMPERATURES = re.compile(r"TOOL +([0-9]+\.[0-9]) C(?: +ADC [0-9]+)?\n"
	r"BED +([0-9]+\.[0-9]) C(?: +ADC [0-9]+)?")
READS = ("M105", "M119", "M503", "SETTINGS?", "SWITCHES?", "UART?", "BENCH?", "RESET?", "PATH?")
FAST_SCAN_MAX_US = 525
FAST_STEP_MIN_US = 625
RELAXED_PROBE_RELEASES = ("dev-20", "dev-21", *RINGS_RELEASES)
LONG_PANEL_RELEASES = ("dev-21", *RINGS_RELEASES)
FAST_PROBE_RELEASES = ("dev-18", "dev-19", *RELAXED_PROBE_RELEASES)
INDEPENDENT_COLD_RELEASES = ("dev-19", *RELAXED_PROBE_RELEASES)
RELAXED_FAST_SCAN_MAX_US = 1250
RELAXED_LAG_MAX_US = 2500
RINGS_REPORT_TIMEOUT = 5
WATCH_CLOCK_RELEASES = ("dev-23", "dev-24", "dev-25", "dev-26", "dev-27", "dev-28", "dev-29", "dev-29c")
WATCH_CLOCK = "CLOCK HSE PLL9 CFGR:1934858 BRR:78 TICKS:9"
RELAXED_SCAN = re.compile(r"WINDOWS ([0-9]+) SINGLE ([0-9]+) MAXUS ([0-9]+) D10 ([0-9]+) "
	r"SLOW ([0-9]+) LATE ([0-9]+) LAGUS ([0-9]+) GUARD ([A-Z][A-Z0-9 ]*)")
# DEV-19 fixed-profile geometry gives a maximum excursion for each
# tower and a maximum difference from the first tower to make contact.
EDGE_SEEK_ABSOLUTE = (25369, 25361, 25346)
EDGE_SEEK_SPREAD = (11615, 11607, 11592)
# The fixed geometry has equal carriage ceilings. Its conservative
# minimum rod projections differ by three steps on the Z tower.
EDGE_SEEK_ABSOLUTE_UNTRIMMED = (25343, 25343, 25346)
EDGE_SEEK_SPREAD_UNTRIMMED = (11589, 11589, 11592)


def check_scan(row, windows=160, *, max_us=3999, check_difference=True):
	m = re.fullmatch(rf"WINDOWS {windows} SINGLE ([0-9]+) MAXUS ([0-9]+) D10 ([0-9]+) GUARD OK", row)
	require(m is not None, "Cold input check failed or incomplete")
	single, elapsed, diff = map(int, m.groups())
	require(single <= windows and 0 < elapsed <= max_us and (not check_difference or diff <= 50),
		"Cold input check outside limits")


def check_relaxed_scan(row, windows=160, *, fast=False, motion=False, report=None):
	m = RELAXED_SCAN.fullmatch(row)
	require(m and int(m[1]) == windows, "Cold input check failed or incomplete")
	require(m[8] == "OK", f"Cold input guard failed. {m[8]}")
	single, elapsed, _, slow, late, lag = map(int, m.groups()[1:7])
	max_us = RELAXED_FAST_SCAN_MAX_US if fast else 3999
	require(single <= windows and 0 < elapsed <= max_us, "Cold input check outside limits")
	require(slow <= windows and bool(slow) == (fast and elapsed > FAST_SCAN_MAX_US), "Inconsistent slow scan count")
	if motion:
		# A warning starts above one period or 1000 us, whichever is
		# shorter. Every active period is at least FAST_STEP_MIN_US.
		consistent = lag > FAST_STEP_MIN_US if late else lag <= 1000
		require(late <= windows and lag <= RELAXED_LAG_MAX_US and consistent, "Tick timing outside limits")
	else:
		require(late == lag == 0, "Unexpected tick timing without motion")
	if report is not None and (slow or late):
		report(f"Timing warning. {slow} slow ADC scans, {late} late ticks, maximum tick lateness {lag} us.")


def within_cold_limits(nozzle, bed, release):
	return 12 <= nozzle <= 32 and 12 <= bed <= 32 and (release in INDEPENDENT_COLD_RELEASES or abs(nozzle-bed) <= 5)


def within_warm_limits(nozzle, bed):
	return 5 <= nozzle < 225 and 5 <= bed < 70


def check_fast(row, seek_groups, level_groups):
	m = re.fullmatch(r"FAST US SEEK:([0-9]+)/([0-9]+) LEVEL:([0-9]+)/([0-9]+) MAX:([0-9]+)", row)
	require(m is not None, "Missing or malformed fast step report")
	seek, seek_us, level, level_us, longest = map(int, m.groups())
	intervals = ((seek, seek_us, seek_groups), (level, level_us, level_groups))
	for count, elapsed, groups in intervals:
		require(count <= max(0, groups-1), "Fast interval count exceeds the motion groups")
		require(count*FAST_STEP_MIN_US <= elapsed <= count*longest, "Fast interval total outside limits")
	if seek or level:
		# One phase must contain the longest interval and still leave
		# at least one full period for every other interval in that phase.
		require(any(count and elapsed >= longest+(count-1)*FAST_STEP_MIN_US for count, elapsed, _ in intervals),
			"Fast interval maximum is unsupported by the totals")
	else:
		require(longest == 0, "Fast interval maximum with no intervals")


CLEAR = ["X     PA15  LOW   OPEN", "Y     PA12  LOW   OPEN", "Z     PC4   LOW   OPEN", "PROBE PA11  HIGH  OPEN"]


def reference_limit(settings):
	require(type(settings) is list and len(settings) == 16, "settings must be a list of exactly 16 rows")
	require(all(type(row) is str and row.isascii() for row in settings), "settings rows must be ASCII strings")
	number = r"(?:0|[1-9][0-9]{0,4})\.[0-9]{3}"
	length = re.fullmatch("LENGTH XYZ " + number + " " + number + " (" + number + ")", settings[8])
	require(length is not None, "malformed LENGTH settings row")
	rod = re.fullmatch("ROD " + number + " RADIUS " + number + " PRINTABLE " + number + " LIFT (" + number + ")", settings[11])
	require(rod is not None, "malformed ROD settings row")
	z_max = int(length.group(1).replace(".", ""))
	lift = int(rod.group(1).replace(".", ""))
	require(0 < z_max <= 230000, "Z length out of range")
	require(0 <= lift < z_max, "LIFT out of range")
	# Truncate the Z maximum to whole steps before subtracting the fractional lift.
	height = ((z_max * 80 // 1000) * 1000 - lift * 80) // 1000
	require(height >= 800, "reference height too small")
	return height + 160


def contact_profiles(settings):
	# reference_limit has already checked the LENGTH and ROD rows.
	# The extruder never steps during any of these three tests.
	rows = tuple(settings[2:-1])
	xyz, _, e = rows[5].rpartition(" ")
	if (rows[:5] != CENTER_SETTINGS[:5] or xyz != CENTER_SETTINGS[5].rpartition(" ")[0]
			or not re.fullmatch(r"-?[0-9]+\.[0-9]{3}", e)):
		return False, False
	vertical = (rows[6].endswith(" 218.529") and rows[9].endswith(" LIFT 0.000")
		and rows[8] == CENTER_SETTINGS[8] and rows[7].endswith(" 30.000"))
	return vertical, vertical and rows[6:] == CENTER_SETTINGS[6:-1]


def reference_phases(release):
	phases = ("SEEK", "BACK", "REPEAT", "ALIGN")
	return phases+("TRAVEL",) if release in TWO_PASS else phases


def phase_counts(phase, row):
	m = re.fullmatch(phase+r" X:(\d+) Y:(\d+) Z:(\d+)", row)
	require(m is not None, "Missing or out-of-order homing phase")
	return tuple(map(int, m.groups()))


def center_counts(row, release):
	if release in PAIRED_PROBE_RELEASES:
		m = re.fullmatch(r"CENTER DOWN:([0-9]+) UP:([0-9]+) FIRST:([0-9]+) Z:([0-9]+)", row)
		require(m is not None, "Missing first or second center contact")
		down, up, first, z = map(int, m.groups())
		require(1440 <= first <= 1640 and abs(first-z) <= 20, "Center contacts disagree")
		# The fast stroke cancels out. Total descent includes the 2 mm backoff.
		extra = 160
	else:
		m = re.fullmatch(r"CENTER DOWN:([0-9]+) UP:([0-9]+) Z:([0-9]+)", row)
		require(m is not None, "Missing center contact")
		down, up, z = map(int, m.groups())
		first, extra = None, 0
	require(0 < down == up and 1440 <= z <= 1640 and down+z == 16682+extra, "Invalid center contact or return")
	return down, up, first, z


def check_reference(rows, result, trims, release="dev-09", *, limit=None, center=False, grid=False, rings=False,
		edge_profile=False, report=None):
	phases = reference_phases(release)
	counts = [phase_counts(phase, row) for phase, row in zip(phases, rows)]
	require(not center or release in CONTACT_BUILDS, "Unknown center cycle")
	require(not grid or (release in GRIDS and not center and not rings), "Unknown grid cycle")
	require(not rings or (release in RINGS_RELEASES and not center), "Unknown ring survey cycle")
	survey = grid or rings
	size = GRIDS[release][0] if grid else 0
	report_rows = RINGS_ROW_COUNT if rings else size
	require(len(rows) == len(phases)+1+int(center)+int(survey)+report_rows and len(counts) == len(phases),
		"Missing homing report")
	seek, back, repeat, align = counts[:4]
	if release in ("dev-10", "dev-11", "dev-12"):
		# DEV-11 derives the actual stop from the saved profile. The
		# largest supported frame has 230 mm of travel and 2 mm release.
		limits = (640, 1280, 320) if release == "dev-10" else (232*80,)*3
		require(all(1 <= n <= cap for n, cap in zip(seek, limits)), "Independent approach outside limits")
		require(back == (800,)*3 and repeat == align == (0,)*3, "Expected one common 10 mm descent")
		groups = max(seek)+800
		require(result == f"DONE GROUPS {groups} LOCKED RESET", "Unexpected pulse group count")
		# Three clear samples, three confirming the last contact, one final release check.
		windows = groups+7
		if release == "dev-12":
			# The final contact can take three through eight samples
			# to settle. The tower is stationary during those samples.
			m = re.match(r"WINDOWS ([0-9]+) ", rows[4])
			require(m and windows <= int(m[1]) <= windows+5, "Invalid switch settling interval")
			windows = int(m[1])
		check_scan(rows[4], windows)
		return
	if release in TWO_PASS:
		require(type(limit) is int and 960 <= limit <= 232*80, "Missing saved travel limit")
		if release in RELAXED_PROBE_RELEASES:
			require(len(trims) == 3 and all(type(n) is int and 0 <= n <= 40 for n in trims) and min(trims) == 0,
				"Invalid endstop trims")
		if release == "dev-19" or (release in RELAXED_PROBE_RELEASES and edge_profile):
			first = min(seek)
			require(1 <= first <= limit, "First contact outside saved limit")
			absolutes, spreads = EDGE_SEEK_ABSOLUTE, EDGE_SEEK_SPREAD
			if release in RELAXED_PROBE_RELEASES:
				absolutes = tuple(n+trim for n, trim in zip(EDGE_SEEK_ABSOLUTE_UNTRIMMED, trims))
				spreads = tuple(n+trim for n, trim in zip(EDGE_SEEK_SPREAD_UNTRIMMED, trims))
			limits = (max(limit, min(absolute, first+spread))
				for absolute, spread in zip(absolutes, spreads))
			require(all(n <= cap for n, cap in zip(seek, limits)), "First approach exceeds a tower limit")
		else:
			require(1 <= min(seek) and max(seek) <= limit, "First contact outside saved limit")
		require(counts[4] == (640,)*3, "Unexpected travel after alignment")
	else:
		require(release == "dev-09", "Unknown reference cycle")
		require(min(seek) >= 1 and max(seek) <= 640 and max(seek)-min(seek) <= 80, "First contact outside limits")
	require(back == (160,)*3 and min(repeat) >= 140 and max(repeat) <= 180, "Unexpected second contact")
	require(align == tuple(160+n for n in trims), "Wrong release steps for saved trims")
	groups = sum(map(max, counts))
	z = None
	if release in RELAXED_PROBE_RELEASES:
		if center or survey or edge_profile:
			require(limit == 17642, "Wrong probe travel profile")
		if survey:
			require(trims == (26, 18, 0), "Wrong probe travel profile")
	elif center or grid or release == "dev-19":
		require(limit == 17642 and trims == (26, 18, 0), "Wrong probe travel profile")
	if survey:
		z, travel = check_grid(rows[len(phases):-1], release, rings=rings)
		groups += travel
	if center:
		down, up, _, z = center_counts(rows[-2], release)
		groups += down+up
	require(result == f"DONE GROUPS {groups} LOCKED RESET", "Unexpected pulse group count")
	# Three no-step samples in each of CHECK, SEEK, BACK, REPEAT and ALIGN.
	# Each contact adds three stationary samples and a release check.
	# Paired probe versions make two contacts per point. The grid ends with three
	# more samples at the return point before the final lift.
	points = len(z) if survey else int(center)
	paired = release in PAIRED_PROBE_RELEASES
	windows = groups+15+points*(8 if paired else 4)+3*int(survey)
	if release in TWO_PASS:
		m = re.match(r"WINDOWS ([0-9]+) ", rows[-1])
		# Two homing approaches allow 2*(16-3) additional observations
		# on DEV-20 and later, and 2*(8-3) on prior builds. Each probe contact permits five
		# extra samples and a suppressed pulse. A late release at the
		# end of the first backoff can add two more stationary samples.
		home_extra = 26 if release in RELAXED_PROBE_RELEASES else 10
		extra = home_extra+points*(14 if paired else 6)
		require(m and windows <= int(m[1]) <= windows+extra, "Invalid repeat settling interval")
		windows = int(m[1])
	if release in RELAXED_PROBE_RELEASES:
		check_relaxed_scan(rows[-1], windows, fast=True, motion=True, report=report)
	else:
		check_scan(rows[-1], windows, max_us=FAST_SCAN_MAX_US if release in FAST_PROBE_RELEASES else 3999,
			check_difference=release not in INDEPENDENT_COLD_RELEASES)
	return z


class Session:
	def __init__(self, link, *, release="dev-03", clock=time.monotonic, pause=time.sleep, report=print):
		require(release in ACTIONS, "Unknown bench application")
		self.release = release
		self.seek_limit = None
		self.edge_profile = False
		self.link, self.clock, self.pause, self.report = link, clock, pause, report

	def identify(self, expected=None):
		mode, image, state = usb.info(self.link)
		require(mode == "APP" and state == "OK" and usb.identify(image) == self.release,
			"Expected confirmed "+self.release.upper())
		require(expected is None or expected == image, "Unexpected change of image")
		usb.healthy(self.link, image, trial=True)
		return image

	def read_line(self, end, heartbeat=False):
		line = bytearray()
		while self.clock() < end:
			if heartbeat and self.clock() >= self.due:
				require(self.link.port.write(b".") == 1, "Heartbeat write failed")
				self.due = self.clock()+0.04
			block = self.link.port.read_until(b"\n", 156)
			if self.clock() > end:
				break
			line.extend(block)
			require(len(line) <= 156, "Reply too long")
			if line.endswith(b"\n"):
				row = line.decode("ascii").removesuffix("\n").removesuffix("\r")
				if self.release not in TWO_PASS:
					row = row.strip()
				require(row and not row.startswith(("ERR", "Error:")), row or "Empty reply")
				return row
		raise TimeoutError("Missing or incomplete reply")

	def query(self, command):
		require(command in READS or (command == "ADC DMA?" and self.release in RINGS_RELEASES), "Unknown query")
		self.link.send(command)
		end = self.clock()+15
		rows = []
		while len(rows) < 18:
			row = self.read_line(end)
			if command == "M105":
				match = COLD.fullmatch(row)
				require(match is not None, "Unexpected temperature or power report")
				return tuple(map(float, match.groups()))
			if row == "ok":
				return rows
			rows.append(row)
		raise UpdateError("Too many rows")

	def idle(self, *, warm=False):
		t, b = self.query("M105")
		if warm:
			require(within_warm_limits(t, b), f"Nozzle {t:.1f} C or bed {b:.1f} C outside start limits")
		else:
			require(within_cold_limits(t, b, self.release), "Start with a cold printer")
		label = "Nozzle" if warm else "Cold nozzle"
		self.report(f"{label} {t:.1f} C, bed {b:.1f} C. Both targets and power reports are zero.")
		rows = self.query("BENCH?")
		require(len(rows) == 2 and rows[0] == "CHECKING LOCKED"
			and (rows[1] == SUCCESS or (warm and rows[1] == WARM_SUCCESS)), "Preflight did not pass")
		self.report(rows[-1])

	def reference_profile(self, *, center=False, grid=False):
		require(self.query("M119") == CLEAR, "A switch or the probe is active")
		settings = self.query("SETTINGS?")
		require(len(settings) == 16 and settings[:2] == ["EEPROM CHECKING", "EEPROM 16 CHECKSUM OK READ ONLY"],
			"Missing saved profile")
		m = re.fullmatch(r"ENDSTOP STEPS XYZ (\d+) (\d+) (\d+)", settings[-1])
		require(m is not None, "Missing endstop trims")
		trims = tuple(map(int, m.groups()))
		require(min(trims) == 0 and max(trims) <= 40, "Invalid endstop trims")
		if self.release in TWO_PASS:
			self.seek_limit = reference_limit(settings)
			if self.release in INDEPENDENT_COLD_RELEASES:
				self.report("First contact limit", self.seek_limit, "steps")
			else:
				self.report("Maximum first approach", self.seek_limit, "steps per tower")
		if self.release in RELAXED_PROBE_RELEASES:
			vertical, self.edge_profile = contact_profiles(settings)
			if grid:
				require(self.edge_profile and settings[-1] == CENTER_SETTINGS[-1], "Unexpected probe profile")
			elif center:
				require(vertical, "Unexpected probe profile")
		elif center or grid or self.release == "dev-19":
			require(self.release in CONTACT_BUILDS and tuple(settings[2:]) == CENTER_SETTINGS, "Unexpected probe profile")
		if center or grid:
			history = self.query("SWITCHES?")
			require(len(history) == 4, "Missing switch history")
			for name, row in zip(("X", "Y", "Z", "PROBE"), history):
				match = re.fullmatch(name+r" OPEN HITS ([0-9]+)  RELEASES ([0-9]+)", row)
				require(match is not None, "Check the released inputs")
			require(match[1] == match[2] and int(match[1]) > 0,
				"Start with the probe open. Press and release it once after the watchdog check.")
			self.report(history[-1])
		self.report(settings[-1])
		return trims

	def heating(self, end, stationary):
		# Heartbeats stop if the live stream goes silent. The firmware
		# locks heat and motion before sending its final BED record.
		self.bed_trace = BedTrace(stationary)
		while True:
			row = self.read_line(min(end, self.clock()+8), True)
			self.report(row)
			if row.startswith("BED "):
				self.bed_trace.finish(row)
				break
			self.bed_trace.receive(row)
		end = self.clock()+RINGS_REPORT_TIMEOUT
		return self.locked_result(end, "bed") if stationary else self.read_line(end)

	def locked_result(self, end, test, *, feed_steps=0):
		row = self.read_line(end)
		guard = RELAXED_SCAN.fullmatch(row)
		require(guard, f"Missing {test} check guard")
		self.report(row)
		row = self.read_line(end)
		expected = FEED_LIMITS[test].steps if test in FEED_LIMITS else 0
		require(row in (f"DONE GROUPS {expected} LOCKED RESET", f"ABORT GROUPS {feed_steps} LOCKED RESET"),
			f"Unexpected pulse count or missing {test} lock")
		if row.startswith("DONE "):
			require(int(guard[1]) > 0, "Empty sample count")
			check_relaxed_scan(guard[0], int(guard[1]), fast=True, report=self.report)
		return row

	def nozzle_check(self, test):
		self.nozzle_trace = NozzleTrace(test, direct=self.release in WARM_RELEASES and test in WARM_NOZZLE_ACTIONS)
		end = self.clock()+NOZZLE_BUDGET_SECONDS[test]+2
		while True:
			# Allow serial scheduling time beyond the 1.125 s wire cadence.
			# Stop sending heartbeats on silence or an invalid live report.
			row = self.read_line(min(end, self.clock()+2), True)
			if row.startswith("NOZZLE "):
				self.nozzle_trace.finish(row)
				self.report(row)
				end = self.clock()+RINGS_REPORT_TIMEOUT
				if test in FEED_LIMITS:
					row = self.read_line(end)
					steps = self.nozzle_trace.finish_feed(row)
					self.report(row)
					return self.locked_result(end, test, feed_steps=steps)
				return self.locked_result(end, "nozzle")
			self.nozzle_trace.receive(row)
			self.report(row)

	def once(self, test):
		require(test in ACTIONS[self.release], "Unknown bench test")
		# Never retry an action, even after a timeout. No heartbeat for
		# the timer-only reset or before the board requests a heartbeat.
		self.link.send("BENCH "+test.upper())
		end = self.clock()+12
		require(self.read_line(end) == "CHECKING LOCKED", "Test did not start locked")
		row = self.read_line(end)
		if test in ("timer", "watch"):
			if test == "watch" and self.release in FAST_PROBE_RELEASES:
				if self.release in WATCH_CLOCK_RELEASES:
					if row != WATCH_CLOCK:
						# An armed WATCH can fail before clock readback. The
						# failure still has a guard and a final lock report.
						guard = RELAXED_SCAN.fullmatch(row)
						require(guard and guard[8] != "OK", "Missing or unexpected 72 MHz clock readback")
						self.report(row)
						abort = self.read_line(end)
						require(abort == "ABORT TIMER 0 LOCKED RESET", "Missing WATCH abort report")
						self.report(abort)
						raise UpdateError(f"Cold input guard failed. {guard[8]}")
					self.report(row)
					row = self.read_line(end)
				if self.release in RELAXED_PROBE_RELEASES:
					check_relaxed_scan(row, fast=True, report=self.report)
				else:
					check_scan(row, max_us=FAST_SCAN_MAX_US, check_difference=self.release not in INDEPENDENT_COLD_RELEASES)
				self.report(row)
				row = self.read_line(end)
			require(row == "DONE TIMER 0 LOCKED RESET", "Timer did not start")
			return row
		if "sense" in ACTIONS[self.release]:
			require(row == "SAMPLING LOCKED", "Missing locked sampling check")
			row = self.read_line(end)
			if row.startswith("WINDOWS "):
				self.report(row)
			if test == "sense":
				if self.release in RELAXED_PROBE_RELEASES:
					check_relaxed_scan(row)
				else:
					check_scan(row, check_difference=self.release not in INDEPENDENT_COLD_RELEASES)
				require(self.read_line(end) == "ok", "Missing scan confirmation")
				return row
		if test == "clean":
			require(row == "WAIT USB CLEAN", "Missing USB cleaning request")
			self.report("Stationary nozzle cleaning at 215 C. Probe off. Heatsink fan on. Touch the screen to stop.")
			end = self.clock()+2
		else:
			require(row == "WAIT PANEL", "Missing panel confirmation")
			self.report("Waiting for the local hold and release. Touch CANCEL to stop.")
			end = self.clock()+(62 if self.release in LONG_PANEL_RELEASES else 32)
		self.due = self.clock()
		before = [self.read_line(end, True), self.read_line(end, True)]
		require(before[0].startswith("TOOL ") and before[1].startswith("BED "), "Missing sensor reports")
		if self.release in WARM_RELEASES and test in WARM_NOZZLE_ACTIONS:
			match = START_TEMPERATURES.fullmatch("\n".join(before))
			require(match, "Malformed nozzle or bed start reading")
			t, b = map(float, match.groups())
			require(within_warm_limits(t, b), f"Nozzle {t:.1f} C or bed {b:.1f} C outside panel start limits")
		require(self.read_line(end, True) == "START", "No start report")
		self.report("Before", *before)
		reference_time = 122 if self.release in ("dev-11", "dev-12", *TWO_PASS) else 16
		duration = {"center": 322, "reference": reference_time}.get(test, 3)
		survey = test in SURVEY_ACTIONS
		if survey:
			size, _, budget = GRIDS[self.release]
			duration = reference_time+budget
		rings = test in ("rings", "hotrings")
		if test == "checkbed":
			return self.heating(self.clock()+24, True)
		if test in NOZZLE_BUDGET_SECONDS:
			return self.nozzle_check(test)
		end = self.clock()+duration+(900 if test == "hotrings" else 0)
		row = self.heating(end, False) if test == "hotrings" else self.read_line(end, True)
		if test in REFERENCE_ACTIONS:
			# The first phase report comes only after the drives are locked.
			# Stop the heartbeat now. Do not echo a shifted measurement row
			# if a phase or the summary was lost on the serial link.
			if rings:
				end = self.clock()+RINGS_REPORT_TIMEOUT
			phases = reference_phases(self.release)
			self.phases = [row, *(self.read_line(end) for _ in phases[1:])]
			paired_center = test == "center" and self.release in PAIRED_PROBE_RELEASES
			fast = self.release in FAST_PROBE_RELEASES
			level_groups = 0
			if survey or paired_center:
				for name, phase in zip(phases, self.phases):
					phase_counts(name, phase)
			if survey:
				count, report_rows = (RINGS_TOTAL, RINGS_ROW_COUNT) if rings else (size*size, size)
				summary = self.read_line(end)
				label = "RINGS" if rings else "GRID"
				m = re.fullmatch(rf"{label} IN:(\d+) XY:(\d+) DOWN:(\d+) UP:(\d+) OUT:(\d+) COUNT:(?:0|{count})", summary)
				require(m is not None, "Missing grid summary")
				if fast:
					level_groups = sum(map(int, m.groups()))
				self.phases.append(summary)
				if summary.endswith(f" COUNT:{count}"):
					self.phases.extend(self.read_line(end) for _ in range(report_rows))
			elif test == "center":
				self.phases.append(self.read_line(end))
				if paired_center:
					m = re.fullmatch(r"CENTER DOWN:(\d+) UP:(\d+) FIRST:\d+ Z:\d+", self.phases[-1])
					require(m is not None, "Missing two-stage center summary")
					if fast:
						level_groups = sum(map(int, m.groups()))
			if fast:
				self.fast_report = (self.read_line(end), max(phase_counts("SEEK", self.phases[0])), level_groups)
			self.phases.append(self.read_line(end))
			row = self.read_line(end)
			if survey or paired_center or fast:
				guard = RELAXED_SCAN if self.release in RELAXED_PROBE_RELEASES else r"WINDOWS \d+ SINGLE \d+ MAXUS \d+ D10 \d+ GUARD [A-Z][A-Z0-9 ]*"
				require(re.fullmatch(guard, self.phases[-1]), "Missing contact guard")
				require(re.fullmatch(r"(?:DONE|ABORT) GROUPS \d+ LOCKED RESET", row), "Missing final contact lock report")
				# Keep both center heights and all map rows private until the
				# restart and independent travel checks have also succeeded.
				for diagnostic in (*self.phases[:len(phases)+int(survey)], self.phases[-1]):
					self.report(diagnostic)
			else:
				require(row.endswith(" LOCKED RESET"), "Missing final homing lock report")
				for diagnostic in self.phases:
					self.report(diagnostic)
			return row
		if self.release == "dev-08":
			self.report(row)
			require(row.startswith("WINDOWS "), "Missing scan after activation")
			observation = row
			row = self.read_line(end)
			if row.startswith("DONE "):
				check_scan(observation)
		sampled = row.startswith("TOOL ")
		if sampled:
			second = self.read_line(end, True)
			require(test in ("nozzle", "bed") and second.startswith("BED "), "Missing end sensor reports")
			self.report("After", row, second)
			row = self.read_line(end, True)
		require(row.endswith(" LOCKED RESET"), "Missing final lock report")
		if row.startswith("ABORT "):
			return row
		if test in ("lower", "descend"):
			count = 40 if test == "lower" else 160
			require(row == f"DONE STEPS {count} LOCKED RESET", "Unexpected step count")
		else:
			match = re.fullmatch(r"DONE HEAT US (\d+) LOCKED RESET", row)
			limit = 400000 if test == "nozzle" else 700000
			require(sampled and match is not None and limit-40000 <= int(match.group(1)) <= limit,
				"Unexpected pulse duration")
		return row

	def check_reset(self, expected):
		# The Q5 has taken more than seven seconds to reach the application.
		# Do not query the monitor during its automatic startup window.
		end = self.clock()+20
		require(usb.decode(self.read_line(end)) == ("BOOT", expected, "OK"), "Unexpected boot selection")
		require(self.read_line(end) == usb.RELEASES[self.release].identity, "Unexpected firmware at restart")
		require(self.read_line(end) == usb.LOCKS, "Missing output locks at restart")
		require(usb.decode(self.read_line(end)) == ("APP", expected, "OK"), "Unexpected restart image")
		self.identify(expected)
		flag = self.query("RESET?")
		self.report("After restart", *flag)
		require(flag == ["IWDG FLAG SET"], "Independent watchdog flag missing after restart")
		readings = self.query("M105")
		self.report("After restart nozzle and bed", *readings)
		return readings

	def run(self, action):
		require(action in ("check", "preview", *ACTIONS[self.release]), "Invalid action for selected build")
		image = self.identify()
		self.report("Confirmed "+self.release.upper(), image.fields())
		if action == "dma":
			rows = self.query("ADC DMA?")
			match = re.fullmatch(r"DMA PAIRS:16 TOOL:([1-9][0-9]{0,3}) BED:([1-9][0-9]{0,3})", rows[0]) if len(rows) == 1 else None
			require(match and all(4 <= int(v) <= 4088 for v in match.groups()), "Invalid DMA sensor report")
			self.report(rows[0])
			return tuple(map(int, match.groups()))
		warm = self.release in WARM_RELEASES and action in WARM_ACTIONS
		self.idle(warm=warm)
		if action == "check":
			for command in ("RESET?", "M119", "M503", "SWITCHES?", "UART?"):
				self.report(*self.query(command))
			return
		if action == "preview":
			rows = self.query("PATH?")
			require(len(rows) == 3 and rows[0] == "CHECKING LOCKED" and rows[2] == SUCCESS
				and rows[1].startswith("SIM ONLY NODES:"), "Incomplete path preview")
			self.report(rows[1])
			return
		if action not in ("timer", "watch", "sense"):
			require(self.query("RESET?") == ["IWDG FLAG SET"], "Run the locked timer check first")
		survey = action in SURVEY_ACTIONS
		if action in REFERENCE_ACTIONS:
			trims = self.reference_profile(center=action == "center", grid=survey)
		timeout = self.link.port.timeout
		try:
			self.link.port.timeout = 0.015
			row = self.once(action)
		finally:
			self.link.port.timeout = timeout
		if action == "sense":
			self.identify(image)
			self.idle(warm=warm)
			return
		nozzle_check = action in NOZZLE_BUDGET_SECONDS
		if not nozzle_check or row.startswith("ABORT "):
			self.report(row)
		t, b = self.check_reset(image)
		if warm:
			require(within_warm_limits(t, b), "Check nozzle and bed temperatures after restart")
		z = None
		if action in REFERENCE_ACTIONS:
			inputs = self.query("M119")
			self.report("After restart", *inputs)
			if self.release in FAST_PROBE_RELEASES:
				fast_row, seek_groups, level_groups = self.fast_report
				check_fast(fast_row, seek_groups, level_groups)
				self.report(fast_row)
			require(row.startswith("DONE "), "Motion stopped. Check the phase counts and the guard before another request")
			z = check_reference(self.phases, row, trims, self.release, limit=self.seek_limit,
				center=action == "center", grid=action == "grid", rings=action in ("rings", "hotrings"),
				edge_profile=self.edge_profile, report=self.report)
			require(inputs == CLEAR, "Check the final switch states")
			if action in ("center", "grid", "rings"):
				require(within_cold_limits(t, b, self.release), "Check temperatures after contact")
		if nozzle_check:
			inputs = self.query("M119")
			self.report("After restart", *inputs)
			require(inputs == CLEAR, "Check the final switch states")
		if action in FEED_LIMITS:
			feed_result = self.nozzle_trace.verify_feed(done=row.startswith("DONE "))
		require(row.startswith("DONE "), "Test stopped before completion")
		if action in HEATED_ACTIONS:
			self.bed_trace.verify(t, b, self.report)
		if nozzle_check:
			nozzle_result = self.nozzle_trace.verify(t, b)
		if action in ("nozzle", "bed"):
			for _ in range(20):
				self.pause(1)
				t, b = self.query("M105")
				self.report(f"After pulse T:{t:.1f} B:{b:.1f} C")
				require(10 <= t <= 35 and 10 <= b <= 35, "Unexpected reading. Switch off and inspect the printer")
		self.identify(image)
		if nozzle_check:
			self.report(row)
			self.report(nozzle_result)
		if action in FEED_LIMITS:
			self.report(feed_result)
		if survey:
			datum = f"Center {inner_mean(z)/80:.4f}" if len(z) == 25 else f"Mean of four inner points {inner_mean(z)/80:.6f}"
			condition = "heated" if action == "hotrings" else "cold"
			self.report(f"Verified {len(z)} {condition} measurements. {datum} mm. Range {(max(z)-min(z))/80:.4f} mm. No correction applied.")
			for row in self.phases[6:-1]:
				self.report(row)
			return z
		if z is not None:
			if self.release in PAIRED_PROBE_RELEASES:
				_, _, first, _ = center_counts(self.phases[-2], self.release)
				self.report(self.phases[-2])
				self.report(f"Fast contact at Z {first/80:.4f} mm. Slow contact difference {(z-first)/80:+.4f} mm.")
			self.report(f"Center contact at Z {z/80:.4f} mm, {(z-1480)/80:+.4f} mm from saved height. No offset applied.")


def main():
	import serial
	from serial.tools.list_ports import comports
	parser = ArgumentParser(description=__doc__, allow_abbrev=False)
	parser.add_argument("action", choices=("check", "preview", *dict.fromkeys(v for a in ACTIONS.values() for v in a)))
	parser.add_argument("--release", choices=tuple(ACTIONS), default="dev-03")
	parser.add_argument("--port", required=True)
	parser.add_argument("--save-grid", type=Path, help="new local CSV for a completed grid or ring survey")
	args = parser.parse_args()
	if args.action not in ("check", "preview", *ACTIONS[args.release]):
		parser.error("Action not available in the selected build")
	if args.save_grid is not None and (args.action not in SURVEY_ACTIONS or args.save_grid.exists() or not args.save_grid.parent.is_dir()):
		parser.error("--save-grid requires grid, rings or hotrings and a new file in an existing folder")
	ports = [p for p in comports() if p.device.casefold() == args.port.casefold()
		and (p.vid, p.pid) == (0x1a86, 0x7523)]
	require(len(ports) == 1, "Q5 serial adapter unavailable")
	port = serial.Serial(port=None, baudrate=115200, timeout=0.25, write_timeout=1)
	port.dtr = port.rts = False
	port.port = ports[0].device
	with port:
		time.sleep(4)
		port.reset_input_buffer()
		session = Session(usb.SerialLink(port), release=args.release, report=lambda *args: print(*args, flush=True))
		heights = session.run(args.action)
	if args.save_grid is not None:
		save(args.save_grid, heights)
		print("Saved the survey on the PC at", args.save_grid)


if __name__ == "__main__":
	try:
		main()
	except (UpdateError, OSError, UnicodeError, KeyboardInterrupt) as error:
		raise SystemExit(f"Stopped. Check the printer before another request. {error}") from error
