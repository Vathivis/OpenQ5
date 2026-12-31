"""Replay both DEV-17 contacts and the long grid command with a modeled restart."""
from bench_client import UpdateError, check_reference, require
from center_client_test import Contact, phases
from grid_client_test import Transcript, ten_rows


class CenterReply(Contact):
	def __init__(self, rows, fail=""):
		super().__init__(fail, release="dev-17")
		self.rows = rows

	def send(self, line):
		if line != "BENCH CENTER":
			return super().send(line)
		self.actions.append(line)
		self.start()
		self.input.extendleft((row+"\r\n").encode("ascii") for row in reversed(self.rows))


def refused(link, command):
	try:
		getattr(link, command)()
	except (UpdateError, TimeoutError):
		require(link.actions == ["BENCH "+command.upper()] and link.timeout == .25, "Retry or timeout change")
		require(not any(line.startswith(("Center contact", "Fast contact", "CENTER ", "Verified ", "ROW "))
			for line in link.reports), "Printed an unverified measurement")
	else:
		raise AssertionError("Accepted invalid "+command+" reply")


def replay_center(rows):
	require(len(rows) == 14 and rows[5] == "START", "Unexpected center transcript")
	wire = CenterReply(rows)
	wire.center()
	require(wire.final and not wire.input and wire.resets == 1 and wire.actions == ["BENCH CENTER"],
		"Missing final checks or repeated action")
	require(rows[11] in wire.reports and "FIRST:1547 Z:1546" in rows[11], "Missing second contact")
	require(any("Fast contact at Z 19.3375 mm. Slow contact difference -0.0125 mm." in line for line in wire.reports),
		"Incorrect first height")
	require(any(line.startswith("Center contact at Z 19.3250 mm") for line in wire.reports), "Not the second height")
	for i in range(6, len(rows)):
		for bad in (rows[:i]+rows[i+1:], rows[:i+1]+rows[i:]):
			refused(CenterReply(bad), "center")
	for fail in ("unlock", "changed", "last-switch", "hot", "late-Q5?", "late-M115", "late-STATUS", "late-CHECK?"):
		refused(CenterReply(rows, fail), "center")
	print("PASS center transcript, second height, 16 lost or duplicated lines and eight bad restarts")


def center_rows(first=1547, second=1546, extra=0):
	down = (16682-first)+(first+160-second)
	groups = 18790+2*down
	return ["CHECKING LOCKED", "SAMPLING LOCKED", "WAIT PANEL", "TOOL 20.1 C", "BED 19.9 C", "START",
		*phases()[:5],
		f"CENTER DOWN:{down} UP:{down} FIRST:{first} Z:{second}",
		f"WINDOWS {groups+23+extra} SINGLE 301 MAXUS 2901 D10 34 GUARD OK",
		f"DONE GROUPS {groups} LOCKED RESET"]


class SlowReport(Transcript):
	def __init__(self, rows, quiet):
		super().__init__(rows, "dev-17")
		self.quiet = quiet

	def send(self, line):
		super().send(line)
		if line == "BENCH GRID":
			before = [self.input.popleft() for _ in range(6)]
			self.input.extendleft([b""]*self.quiet)
			self.input.extendleft(reversed(before))


def verify():
	replay_center(center_rows())
	for first, second in ((1440, 1440), (1640, 1640), (1540, 1520), (1540, 1560)):
		for extra in (0, 24):
			rows = center_rows(first, second, extra)
			got = check_reference(rows[6:-1], rows[-1], (26, 18, 0), "dev-17", limit=17642, center=True)
			require(got == second, "Returned wrong contact")
	bad = [center_rows(extra=-1), center_rows(extra=25), center_rows(1540, 1561), center_rows(1540, 1519),
		center_rows(1439, 1440), center_rows(1641, 1640), center_rows(1440, 1439), center_rows(1640, 1641),
		center_rows()[:6]+phases()]
	for old, new in ((" FIRST:1547", ""), ("UP:15296", "UP:15295"), ("Z:1546", "Z:1547"),
			("DOWN:15296 UP:15296", "DOWN:15136 UP:15136")):
		rows = center_rows()
		require(old in rows[11], "Missing test field")
		rows[11] = rows[11].replace(old, new)
		bad.append(rows)
	for rows in bad:
		refused(CenterReply(rows), "center")

	heights = (1546,)*100
	rows = ten_rows(heights)
	# A 15 ms read timeout models the quiet part of a scan. Permit
	# 2,040 s of activity plus receipt time, but refuse a longer stall.
	good = SlowReport(rows, 136000)
	require(good.grid() == heights and not good.input and good.final and good.resets == 1, "Missing long grid")
	require(good.pulses[-1]-good.pulses[0] > 2039 and max(b-a for a, b in zip(good.pulses, good.pulses[1:])) < .1,
		"Lost grid heartbeat")
	refused(SlowReport(rows, 136200), "grid")
	# DEV-16 and DEV-17 cannot exchange grid reports. A single-pass
	# descent or 25 backoffs also cannot validate 100 paired heights.
	from grid_client_test import survey
	refused(Transcript(rows, "dev-16"), "grid")
	refused(Transcript(rows[:6]+survey(), "dev-17"), "grid")
	for down in (33400, 37400):
		invalid = rows.copy()
		invalid[11] = invalid[11].replace("49400", str(down))
		invalid[-2] = invalid[-2].replace("WINDOWS 297910 ", f"WINDOWS {199110+2*down} ")
		invalid[-1] = f"DONE GROUPS {198292+2*down} LOCKED RESET"
		refused(Transcript(invalid, "dev-17"), "grid")
	print("PASS eight center limits,", len(bad), "bad centers, 2040 s grid, timeout and wrong revisions or backoffs")


if __name__ == "__main__":
	verify()
