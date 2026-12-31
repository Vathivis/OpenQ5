"""Exercise cold grid acceptance on a scripted USB link. Never open a serial port."""
import csv
from pathlib import Path
from tempfile import TemporaryDirectory

from bench_client import Session, UpdateError, check_reference, require
from center_client_test import Contact, phases
from grid_results import point, save

HEIGHTS = (1440, *range(1470, 1493), 1640)


def survey(values=HEIGHTS, extra=0):
	down = 25*1880-sum(values)
	groups = 18790+114227+2*down
	return [
		*phases()[:5],
		f"GRID IN:14802 XY:84623 DOWN:{down} UP:{down} OUT:14802 COUNT:25",
		*(f"ROW {r} Z:"+" ".join(map(str, values[r*5:r*5+5])) for r in range(5)),
		f"WINDOWS {groups+118+extra} SINGLE 688 MAXUS 2865 D10 28 GUARD OK",
		f"DONE GROUPS {groups} LOCKED RESET",
	]


class Grid(Contact):
	def __init__(self, fail="", release="dev-16"):
		super().__init__(fail, release=release)

	def send(self, line):
		if line != "BENCH GRID":
			return super().send(line)
		require(not self.input, "Unexpected command while busy")
		self.actions.append(line)
		rows = ["CHECKING LOCKED", "SAMPLING LOCKED", "WAIT PANEL"]
		if self.fail == "cancel":
			rows += ["Error:Bench blocked CANCELLED"]
		else:
			rows += ["TOOL 20.1 C", "BED 19.9 C", "START", *survey()]
			if self.fail == "abort":
				rows[-8:] = ["GRID IN:14802 XY:84623 DOWN:10000 UP:10000 OUT:14801 COUNT:0",
					"WINDOWS 153130 SINGLE 688 MAXUS 2865 D10 28 GUARD GRID INPUT",
					"ABORT GROUPS 153016 LOCKED RESET"]
			elif self.fail == "empty":
				rows[-8] = rows[-8].replace("COUNT:25", "COUNT:0")
				del rows[-7:-2]
			elif self.fail == "wrong-height":
				rows[-7] = rows[-7].replace("1440", "1441")
			elif self.fail == "bad-end":
				rows[-1] = rows[-1].replace("DONE", "ABORT")
			elif self.fail == "no-guard":
				del rows[-2]
			elif self.fail == "lost-travel":
				del rows[-9]
			elif self.fail == "lost-summary":
				del rows[-8]
			elif self.fail == "extra-row":
				rows.insert(-2, rows[-3])
			elif self.fail == "row-as-phase":
				rows[6] = rows[-7]
			elif self.fail == "row-as-guard":
				rows[-2] = rows[-3]
		for row in rows:
			self.input.extend([row[:1].encode(), b"", (row[1:]+"\r\n").encode()])
			if row == "START" and self.fail in ("", "overdue"):
				self.input.extend([b""]*(73000 if self.fail else 71000))
		if rows[-1].endswith(" LOCKED RESET"):
			self.input.append(None)

	def grid(self):
		return Session(self, release=self.release, clock=lambda: self.now, pause=self.advance,
			report=lambda *args: self.reports.append(" ".join(map(str, args)))).run("grid")


class Transcript(Grid):
	"""Replay a complete motion report followed by a modeled startup."""

	def __init__(self, rows, release):
		super().__init__(release=release)
		self.rows = rows

	def send(self, line):
		if line != "BENCH GRID":
			return super().send(line)
		self.actions.append(line)
		# Queue the startup independently of the motion reply. A dropped
		# terminal line must expose the boot greeting to the parser.
		self.start()
		self.input.extendleft((row+"\r\n").encode("ascii") for row in reversed(self.rows))


def replay(rows, expected):
	require(len(expected) in (25, 100), "Wrong grid size")
	release, count = ("dev-16", 19) if len(expected) == 25 else ("dev-17", 24)
	require(len(rows) == count and rows[5] == "START", "Unexpected grid transcript")
	wire = Transcript(rows, release)
	require(wire.grid() == tuple(expected) and wire.final and not wire.input, "Wrong grid result after reset")
	require(wire.actions == ["BENCH GRID"] and wire.resets == 1, "Repeated grid action")
	tested = 0
	for i in range(6, len(rows)):
		for bad in (rows[:i]+rows[i+1:], rows[:i+1]+rows[i:]):
			wire = Transcript(bad, release)
			try:
				wire.grid()
			except (UpdateError, TimeoutError):
				require(wire.actions == ["BENCH GRID"] and wire.timeout == .25, "Retry or timeout change")
				require(not any(line.startswith(("Verified ", "ROW ")) for line in wire.reports),
					"Unverified measurement was displayed")
				tested += 1
			else:
				raise AssertionError(("Accepted damaged transcript", i))
	print("PASS complete motion reply, modeled restart, and", tested, "single dropped or duplicated lines")


def reports():
	def parse(rows):
		return check_reference(rows[:-1], rows[-1], (26, 18, 0), "dev-16", limit=17642, grid=True)

	for height in (1440, 1480, 1640):
		for extra in (0, 160):
			values = (height,)*25
			require(parse(survey(values, extra)) == values, "Grid boundary rejected")
	bad = [survey((1439,)*25), survey((1641,)*25), survey(extra=-1), survey(extra=161)]
	for index, before, replacement in (
			(0, "17642", "17643"), (4, "640", "639"), (5, "IN:14802", "IN:14801"),
			(5, "XY:84623", "XY:84622"), (5, "DOWN:", "DOWN:1"), (5, "UP:", "UP:1"),
			(5, "OUT:14802", "OUT:14801"), (5, "COUNT:25", "COUNT:24"), (6, "1440", "1441"),
			(6, " 1471", ""), (6, " 1471", " 1471 1471"), (9, "ROW 3", "ROW 2"),
			(10, "1640", "1640 "), (-2, "GUARD OK", "GUARD GRID INPUT"),
			(-2, "MAXUS 2865", "MAXUS 4000"), (-1, "GROUPS ", "GROUPS 1")):
		rows = survey()
		require(before in rows[index], "Bad fixture mutation")
		rows[index] = rows[index].replace(before, replacement)
		bad.append(rows)
	bad += [survey()[:6]+survey()[7:], survey()[:7]+survey()[6:]]
	for rows in bad:
		try:
			parse(rows)
		except UpdateError:
			continue
		raise AssertionError(rows)
	print("PASS six boundary grids and", len(bad), "incomplete or inconsistent reports")


def csv_check(heights):
	# Compare the integer PC export with independent floating-point survey points.
	from native_survey_test import point as expected
	with TemporaryDirectory() as folder:
		path = Path(folder)/"contacts.csv"
		save(path, heights)
		try:
			save(path, (1480,)*25)
		except FileExistsError:
			pass
		else:
			raise AssertionError("Overwrote a survey")
		with path.open(encoding="utf-8", newline="") as src:
			rows = list(csv.DictReader(src))
		require(len(rows) == 25, "Incomplete CSV")
		for order in range(25):
			x, y, index = expected(5, 0, order)
			row, col = divmod(index, 5)
			require(point(row, col) == (x, y), "Wrong projected point")
			z = HEIGHTS[index]
			require(tuple(rows[index].values()) == (str(row), str(col), f"{x/80:.4f}", f"{y/80:.4f}",
				str(z), f"{z/80:.4f}", f"{(z-1480)/80:.4f}", f"{(z-1481)/80:.4f}"), "Mislabeled contact")
	print("PASS 25 row-major CSV coordinates, heights, relative values and new-file protection")


def ten_rows(heights, extra=0):
	down = sum(2040-z for z in heights)
	groups = 18790+149898+29604+2*down
	return [
		"CHECKING LOCKED", "SAMPLING LOCKED", "WAIT PANEL", "TOOL 20.1 C", "BED 19.9 C", "START",
		*phases()[:5],
		f"GRID IN:14802 XY:149898 DOWN:{down} UP:{down} OUT:14802 COUNT:100",
		*(f"ROW {r} Z:"+" ".join(map(str, heights[r*10:r*10+10])) for r in range(10)),
		f"WINDOWS {groups+818+extra} SINGLE 301 MAXUS 2901 D10 34 GUARD OK",
		f"DONE GROUPS {groups} LOCKED RESET",
	]


def ten_points():
	from native_survey_test import point as expected
	values = tuple(1440+(i*53)%201 for i in range(100))
	replay(ten_rows(values), values)
	wire = Transcript(ten_rows(values, 1410), "dev-17")
	require(wire.grid() == values and not wire.input and wire.final, "Longest allowed settling interval")
	require(any("Mean of four inner points" in row for row in wire.reports), "Missing inner average")
	require(not any("Center " in row for row in wire.reports), "Even grid has no center measurement")
	corrupt = [ten_rows(values, -1), ten_rows(values, 1411), ten_rows((1439,)*100), ten_rows((1641,)*100)]
	for at, old, new in ((11, "149898", "84623"), (11, "COUNT:100", "COUNT:25"),
			(17, "ROW 5", "ROW 4"), (21, "ROW 9", "ROW 0"), (12, "1440", "1441")):
		rows = ten_rows(values)
		require(old in rows[at], "Invalid mutation")
		rows[at] = rows[at].replace(old, new)
		corrupt.append(rows)
	for rows in corrupt:
		wire = Transcript(rows, "dev-17")
		try:
			wire.grid()
		except (UpdateError, TimeoutError):
			require(not any(r.startswith(("ROW ", "Verified ")) for r in wire.reports), "Bad grid escaped")
		else:
			raise AssertionError(rows)
	with TemporaryDirectory() as directory:
		path = Path(directory)/"ten.csv"
		save(path, values)
		with path.open(encoding="utf-8", newline="") as src:
			survey_rows = list(csv.DictReader(src))
		require(len(survey_rows) == 100, "Incomplete grid export")
		datum = sum(values[i] for i in (44, 45, 54, 55))
		for order in range(100):
			x, y, index = expected(10, 0, order)
			row, col = divmod(index, 10)
			require(point(row, col, 10) == (x, y) and (x or y), "Wrong projected point")
			data = survey_rows[index]
			require((data["x_mm"], data["y_mm"]) == (f"{x/80:.4f}", f"{y/80:.4f}"), "Misplaced contact")
			require(int(data["contact_steps"]) == values[index] and "from_center_mm" not in data, "Wrong height")
			require(data["from_inner_mean_mm"] == f"{(4*values[index]-datum)/320:.6f}", "Wrong inner mean")
	print("PASS DEV-17 serial, nine rejected reports and all 100 CSV heights at measured coordinates")


def verify():
	reports()
	ten_points()
	replay(["CHECKING LOCKED", "SAMPLING LOCKED", "WAIT PANEL", "TOOL 20.1 C", "BED 19.9 C", "START",
		*survey()], HEIGHTS)
	# The read started in time but its last byte arrived after the deadline.
	wire = Grid()
	wire.input.append(b"START\r\n")
	try:
		Session(wire, release="dev-16", clock=lambda: wire.now).read_line(.009)
	except TimeoutError:
		require(not wire.input and not wire.actions, "Expected one late read and no request")
	else:
		raise AssertionError("Accepted a complete late line")
	center = Contact(release="dev-16")
	center.center()
	require(center.actions == ["BENCH CENTER"] and center.resets == 1, "Missing DEV-16 center regression")
	wire = Grid()
	heights = wire.grid()
	require(heights == HEIGHTS and wire.actions == ["BENCH GRID"] and wire.resets == 1 and not wire.input,
		"Incomplete grid cycle")
	require(wire.pulses[-1]-wire.pulses[0] > 1064 and max(b-a for a, b in zip(wire.pulses, wire.pulses[1:])) < .1,
		"Lost heartbeat during the grid")
	require(wire.reports[-5:] == survey()[6:11] and "Verified 25" in wire.reports[-6], "Missing verified rows")
	csv_check(heights)
	before = ("trial", "power", "switch", "flag", "profile", "polarity", "no-contact", "held", "boot-held", "dropped")
	after = ("cancel", "short", "overdue", "abort", "empty", "wrong-height", "bad-end", "no-guard",
		"lost-travel", "lost-summary", "extra-row", "row-as-phase", "row-as-guard",
		"unlock", "changed", "last-switch", "hot", "late-Q5?", "late-M115", "late-STATUS", "late-CHECK?")
	for fail in before+after:
		wire = Grid(fail)
		try:
			wire.grid()
		except (UpdateError, TimeoutError):
			require(wire.actions == ([] if fail in before else ["BENCH GRID"]), fail)
			require(wire.timeout == .25, "Serial timeout not restored")
			require(not any(r.startswith(("Verified 25", "ROW ")) for r in wire.reports), fail)
			if fail == "abort":
				require(any(r.endswith("GUARD GRID INPUT") for r in wire.reports), "Abort reason was lost")
			if fail in ("abort", "wrong-height", "bad-end", "last-switch"):
				require(wire.resets == 1 and not wire.input, "Missing final lock check")
		else:
			raise AssertionError(fail)
	print("PASS extended heartbeat, DEV-16 center, locked grid restart,", len(before+after),
		"faults without retries or published heights")


if __name__ == "__main__":
	verify()
