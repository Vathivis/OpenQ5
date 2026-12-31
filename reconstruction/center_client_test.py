"""Replay a long supervised DEV-15 contact and reject inconsistent reports without a serial port."""
from bench_client import CENTER_SETTINGS, Session, UpdateError, check_reference, require
from bench_client_test import Transport


def phases(z=1480, extra=0):
	down = 16682-z
	groups = 18790+2*down
	return [
		"SEEK X:17580 Y:17642 Z:264", "BACK X:160 Y:160 Z:160", "REPEAT X:159 Y:162 Z:160",
		"ALIGN X:186 Y:178 Z:160", "TRAVEL X:640 Y:640 Z:640",
		f"CENTER DOWN:{down} UP:{down} Z:{z}",
		f"WINDOWS {groups+19+extra} SINGLE 182 MAXUS 2865 D10 28 GUARD OK",
		f"DONE GROUPS {groups} LOCKED RESET",
	]


class Contact(Transport):
	def __init__(self, fail="", release="dev-15"):
		super().__init__(fail, release=release)
		self.reports = []
		self.final = False

	def request(self, cmd):
		if self.final and self.fail == "late-"+cmd:
			return "UNKNOWN"
		return super().request(cmd)

	def send(self, line):
		require(not self.input, "Unexpected command while busy")
		if line == "M119" and self.resets:
			self.final = True
		if line == "M105" and self.resets and self.fail == "hot":
			rows = ["ok T:45.5 /0.0 B:19.9 /0.0 @:0 B@:0"]
		elif line == "SETTINGS?":
			rows = ["EEPROM CHECKING", "EEPROM 16 CHECKSUM OK READ ONLY", *CENTER_SETTINGS, "ok"]
			if self.fail == "profile":
				rows[10] = "PROBE XYZ 0.000 0.000 18.501"
			if self.fail == "polarity":
				rows[2] = rows[2][:-1]+"1"
		elif line == "SWITCHES?":
			rows = [f"{pin} OPEN HITS 0  RELEASES 0" for pin in "XYZ"]
			rows += [{
				"no-contact": "PROBE OPEN HITS 0  RELEASES 0",
				"held": "PROBE ACTIVE HITS 2  RELEASES 1",
				"boot-held": "PROBE OPEN HITS 1  RELEASES 2",
				"dropped": "PROBE OPEN HITS 1",
			}.get(self.fail, "PROBE OPEN HITS 1  RELEASES 1"), "ok"]
		elif line == "BENCH CENTER":
			self.actions.append(line)
			rows = ["CHECKING LOCKED", "SAMPLING LOCKED", "WAIT PANEL"]
			if self.fail == "cancel":
				rows += ["Error:Bench blocked CANCELLED"]
			else:
				rows += ["TOOL 20.1 C", "BED 19.9 C", "START", *phases()]
				if self.fail == "return":
					rows[-3] = "CENTER DOWN:15202 UP:15201 Z:1480"
				if self.fail == "abort":
					rows[-3:] = ["CENTER DOWN:15242 UP:0 Z:0",
						"WINDOWS 34048 SINGLE 182 MAXUS 2865 D10 28 GUARD CENTER MISS",
						"ABORT GROUPS 34032 LOCKED RESET"]
		else:
			return super().send(line)
		for row in rows:
			self.input.extend([row[:1].encode(), b"", (row[1:]+"\r\n").encode()])
			if row == "START" and self.fail in ("", "overdue"):
				self.input.extend([b""]*(22000 if self.fail else 21000))
		if rows[-1].endswith(" LOCKED RESET"):
			self.input.append(None)

	def center(self):
		Session(self, release=self.release, clock=lambda: self.now, pause=self.advance,
			report=lambda *args: self.reports.append(" ".join(map(str, args)))).run("center")


def verify():
	def parse(rows):
		return check_reference(rows[:-1], rows[-1], (26, 18, 0), "dev-15", limit=17642, center=True)

	for height in (1440, 1480, 1640):
		for extra in (0, 16):
			require(parse(phases(height, extra)) == height, "Bad center height")
	bad = [phases(1439), phases(1641), phases(extra=-1), phases(extra=17)]
	for i, field, altered in (
			(-3, "Z:1480", "Z:1481"), (-3, "UP:15202", "UP:15201"), (-3, "DOWN:15202", "DOWN:15201"),
			(-2, "GUARD OK", "GUARD INPUT"), (-2, "MAXUS 2865", "MAXUS 4000"),
			(-1, "49194", "49193"), (-4, "X:640", "X:641")):
		rows = phases()
		require(field in rows[i], "Invalid mutation")
		rows[i] = rows[i].replace(field, altered)
		bad.append(rows)
	bad += [phases()[:-3]+phases()[-2:], phases()[:-3]+phases()[-3:]*2]
	for rows in bad:
		try:
			parse(rows)
		except UpdateError:
			continue
		raise AssertionError(rows)
	wire = Contact()
	wire.center()
	require(wire.actions == ["BENCH CENTER"] and wire.resets == 1 and not wire.input, "Incomplete contact cycle")
	require(any("18.5000 mm" in r for r in wire.reports), "Missing measured height")
	require(wire.pulses[-1]-wire.pulses[0] > 314 and max(b-a for a, b in zip(wire.pulses, wire.pulses[1:])) < .1,
		"Lost heartbeat on the extended cycle")
	before = ("trial", "power", "switch", "flag", "profile", "polarity", "no-contact", "held", "boot-held", "dropped")
	after = ("cancel", "short", "overdue", "return", "abort", "unlock", "changed", "last-switch",
		"hot", "late-Q5?", "late-M115", "late-STATUS", "late-CHECK?")
	for fail in before+after:
		wire = Contact(fail)
		try:
			wire.center()
		except (UpdateError, TimeoutError):
			require(wire.actions == ([] if fail in before else ["BENCH CENTER"]), fail)
			require(wire.timeout == .25, "Serial timeout not restored")
			require(not any("Center contact at" in r for r in wire.reports), fail)
			if fail in ("abort", "return", "last-switch"):
				require(wire.resets == 1 and not wire.input, "Missing final lock check")
		else:
			raise AssertionError(fail)
	print("PASS center PC client, long heartbeat, 6 valid boundaries,", len(bad), "bad reports,",
		len(before+after), "faults and no retries")


if __name__ == "__main__":
	verify()
