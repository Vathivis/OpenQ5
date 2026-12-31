"""Exercise the PC safety checks with a scripted transport, without pyserial."""
from collections import deque

from bench_client import ACTIONS, CLEAR, Session, SUCCESS, TOOLS, UpdateError, require
import usb_client as usb


class Transport:
	def __init__(self, fail="", release="dev-03"):
		self.release = release
		self.port = self
		self.now, self.timeout, self.fail = 0.0, 0.25, fail
		self.input = deque()
		self.pulses, self.actions = [], []
		self.resets = 0

	def advance(self, span):
		self.now += span

	def start(self):
		self.resets += 1
		image = self.request("Q5?")
		rows = [image.replace(" APP ", " BOOT "), usb.RELEASES[self.release].identity, usb.LOCKS, image]
		if self.fail == "no-app":
			rows.pop()
		elif self.fail == "wrong-id":
			rows[1] = usb.RELEASES["dev-02"].identity
		elif self.fail == "unlock":
			rows[2] = "UNLOCKED"
		elif self.fail == "bad-app":
			rows[3] = image.replace(" OK", " TRIAL")
		elif self.fail == "silent":
			return
		for i, row in enumerate(rows):
			if i in (0, 1):
				self.input.extend([b""]*(17 if i == 0 else 11))
			self.input.extend([row[:1].encode(), b"", (row[1:]+"\r\n").encode()])

	def request(self, cmd):
		require(not self.input, "PC sent a query during startup")
		if self.release not in usb.RELEASES:
			# An implemented bench mode can await reviewed slot pins.
			# Verify that the PC rejects its unknown slot before any action.
			if cmd != "Q5?":
				raise AssertionError("Unexpected query to an unreviewed application")
			return "OQ5/1 APP A 00000005 00000204 00000000 OK"
		release = usb.RELEASES[self.release]
		if cmd == "Q5?":
			state = "TRIAL" if self.fail == "trial" else "OK"
			seq = 6 if self.resets and self.fail == "changed" else (9 if self.release == "dev-07" else 5)
			return f"OQ5/1 APP A {seq:08X} {release.length:08X} {release.crcs['A']:08X} {state}"
		return {"M115": release.identity, "STATUS": "STOPPED" if self.fail == "stop" else usb.LOCKS,
			"CHECK?": "READY LOCKED ADC:OK PANEL:OK"}[cmd]

	def write(self, data):
		require(data == b"." and self.timeout == .015, "Only heartbeats during the panel test")
		self.pulses.append(self.now)
		return int(self.fail != "short")

	def read_until(self, sep, limit):
		require(sep == b"\n" and limit == 156, "Read framing")
		if self.input and self.input[0] is None:
			require(self.timeout == .25, "Heartbeat timeout still active during reset")
			self.input.popleft()
			self.start()
		block = self.input.popleft() if self.input else b""
		self.advance(.01 if block else self.timeout)
		return block

	def send(self, line):
		require(not self.input, "Command during reply")
		t = "ok T:20.1 /0.0 B:19.9 /0.0 @:0 B@:0"
		if line == "M105":
			rows = [t.replace("@:0", "@:1") if self.fail == "power" else t]
		elif line == "BENCH?":
			rows = ["CHECKING LOCKED", "Error:Bench blocked" if self.fail == "block" else SUCCESS, "ok"]
		elif line == "RESET?":
			rows = ["IWDG FLAG CLEAR" if self.fail == "flag" else "IWDG FLAG SET", "ok"]
		elif line == "PATH?":
			rows = ["CHECKING LOCKED", "SIM ONLY NODES:100", SUCCESS, "ok"]
		elif self.release in ("dev-09", "dev-10", "dev-11", "dev-12", "dev-13", "dev-14", "dev-15", "dev-16", "dev-17") and line == "M119":
			blocked = self.fail == "switch" or (self.fail == "last-switch" and self.resets)
			rows = [*CLEAR, "ok"]
			if blocked:
				rows[0] = "X     PA15  HIGH  ACTIVE"
		elif line == "SETTINGS?":
			rows = ["EEPROM CHECKING", "EEPROM 16 CHECKSUM OK READ ONLY", *(["FIELD"]*13),
				"ENDSTOP STEPS XYZ 26 18 0", "ok"]
			if self.release in ("dev-13", "dev-14", "dev-15", "dev-16", "dev-17"):
				rows[8] = "LENGTH XYZ 105.000 105.000 218.529"
				rows[11] = "ROD 214.100 RADIUS 106.900 PRINTABLE 105.000 LIFT 0.000"
				if self.fail == "lift":
					rows[11] = rows[11][:-5]+"0.010"
				elif self.fail == "length":
					rows[8] = rows[8][:-1]
				elif self.fail == "space":
					rows[11] += " "
			if self.fail == "settings":
				rows[1] = "BAD"
			if self.fail == "trim":
				rows[-2] = "ENDSTOP STEPS XYZ 26 41 0"
		elif line in ("UART?", "M119", "M503", "SWITCHES?"):
			rows = ["Open", "ok"]
		else:
			require(line in {"BENCH "+v.upper() for v in ACTIONS[self.release]}, "Unexpected action")
			self.actions.append(line)
			rows = ["CHECKING LOCKED"]
			if line in ("BENCH TIMER", "BENCH WATCH"):
				rows.append("DONE TIMER 0 LOCKED RESET")
			elif line == "BENCH SENSE":
				rows.extend(["SAMPLING LOCKED", self.measure(), "ok"])
			else:
				if "sense" in ACTIONS[self.release] and self.fail != "skip-scan":
					rows.append("SAMPLING LOCKED")
				rows.append("WAIT PANEL")
				if self.fail != "timeout":
					rows += ["TOOL 20.1 C", "BED 19.9 C", "START"]
					if line == "BENCH REFERENCE":
						rows += ["SEEK X:640 Y:632 Z:614", "BACK X:160 Y:160 Z:160",
							"REPEAT X:160 Y:160 Z:160", "ALIGN X:186 Y:178 Z:160",
							"WINDOWS 1161 SINGLE 18 MAXUS 2867 D10 21 GUARD OK", "DONE GROUPS 1146 LOCKED RESET"]
						bad = {
							"range": (-6, "SEEK X:641 Y:632 Z:614"),
							"skew": (-6, "SEEK X:640 Y:632 Z:559"),
							"retract": (-5, "BACK X:160 Y:159 Z:160"),
							"repeat": (-4, "REPEAT X:139 Y:160 Z:160"),
							"order": (-4, "ALIGN X:160 Y:160 Z:160"),
							"align": (-3, "ALIGN X:186 Y:179 Z:160"),
							"intervals": (-2, rows[-2].replace("1161", "1160")),
							"late": (-2, rows[-2].replace("2867", "4000")),
							"wrong-scan": (-2, rows[-2].replace("GUARD OK", "GUARD LINK")),
							"groups": (-1, "DONE GROUPS 1145 LOCKED RESET"),
						}
						if self.release in ("dev-10", "dev-11", "dev-12"):
							rows[-6:] = ["SEEK X:400 Y:1000 Z:160", "BACK X:800 Y:800 Z:800",
								"REPEAT X:0 Y:0 Z:0", "ALIGN X:0 Y:0 Z:0",
								"WINDOWS 1807 SINGLE 15 MAXUS 2858 D10 28 GUARD OK", "DONE GROUPS 1800 LOCKED RESET"]
							bad.update({
								"range": (-6, "SEEK X:641 Y:1000 Z:160"),
								"range-y": (-6, "SEEK X:400 Y:1281 Z:160"),
								"range-z": (-6, "SEEK X:400 Y:1000 Z:321"),
								"zero-seek": (-6, "SEEK X:400 Y:1000 Z:0"),
								"retract": (-5, "BACK X:800 Y:799 Z:800"),
								"repeat": (-4, "REPEAT X:0 Y:1 Z:0"),
								"align": (-3, "ALIGN X:0 Y:0 Z:1"),
								"intervals": (-2, rows[-2].replace("1807", "1806")),
								"late": (-2, rows[-2].replace("2858", "4000")),
								"wrong-scan": (-2, rows[-2].replace("GUARD OK", "GUARD LINK")),
								"groups": (-1, "DONE GROUPS 1799 LOCKED RESET"),
							})
						if self.release in ("dev-11", "dev-12"):
							rows[-6] = "SEEK X:17310 Y:17642 Z:17592"
							rows[-2] = "WINDOWS 18449 SINGLE 1501 MAXUS 2865 D10 28 GUARD OK"
							rows[-1] = "DONE GROUPS 18442 LOCKED RESET"
							bad.update({
								"range": (-6, "SEEK X:18561 Y:17642 Z:17592"),
								"range-y": (-6, "SEEK X:17310 Y:18561 Z:17592"),
								"range-z": (-6, "SEEK X:17310 Y:17642 Z:18561"),
								"zero-seek": (-6, "SEEK X:0 Y:17642 Z:17592"),
								"intervals": (-2, rows[-2].replace("18449", "18448")),
								"late": (-2, rows[-2].replace("2865", "4000")),
								"wrong-scan": (-2, rows[-2].replace("GUARD OK", "GUARD LINK")),
								"groups": (-1, "DONE GROUPS 18441 LOCKED RESET"),
							})
						if self.release == "dev-12":
							bad["settle"] = (-2, rows[-2].replace("18449", "18455"))
							if self.fail == "bounce":
								rows[-2] = rows[-2].replace("18449", "18454")
						if self.release in ("dev-13", "dev-14", "dev-15", "dev-16", "dev-17"):
							rows[-6:] = ["SEEK X:17580 Y:17642 Z:264", "BACK X:160 Y:160 Z:160",
								"REPEAT X:159 Y:162 Z:160", "ALIGN X:186 Y:178 Z:160", "TRAVEL X:640 Y:640 Z:640",
								"WINDOWS 18805 SINGLE 182 MAXUS 2865 D10 28 GUARD OK", "DONE GROUPS 18790 LOCKED RESET"]
							bad = {
								"range": (-7, "SEEK X:18561 Y:17642 Z:264"),
								"range-y": (-7, "SEEK X:17580 Y:18561 Z:264"),
								"range-z": (-7, "SEEK X:17580 Y:17642 Z:18561"),
								"zero-seek": (-7, "SEEK X:0 Y:17642 Z:264"),
								"retract": (-6, "BACK X:160 Y:160 Z:159"),
								"repeat": (-5, "REPEAT X:139 Y:162 Z:160"),
								"order": (-5, rows[-4]),
								"align": (-4, "ALIGN X:186 Y:179 Z:160"),
								"travel": (-3, "TRAVEL X:640 Y:640 Z:639"),
								"intervals": (-2, rows[-2].replace("18805", "18804")),
								"settle": (-2, rows[-2].replace("18805", "18816")),
								"late": (-2, rows[-2].replace("2865", "4000")),
								"wrong-scan": (-2, rows[-2].replace("GUARD OK", "GUARD LINK")),
								"groups": (-1, "DONE GROUPS 18789 LOCKED RESET"),
							}
							if self.fail == "bounce":
								rows[-2] = rows[-2].replace("18805", "18815")
						if self.fail in bad:
							index, content = bad[self.fail]
							rows[index] = content
						if self.fail == "limit":
							if self.release in ("dev-13", "dev-14", "dev-15", "dev-16", "dev-17"):
								del rows[-7]
							rows[-6:] = ["SEEK X:640 Y:640 Z:640", "BACK X:0 Y:0 Z:0", "REPEAT X:0 Y:0 Z:0",
								"ALIGN X:0 Y:0 Z:0", "WINDOWS 644 SINGLE 8 MAXUS 2863 D10 3 GUARD NO CONTACT",
								"ABORT GROUPS 640 LOCKED RESET"]
							if self.release in ("dev-13", "dev-14", "dev-15", "dev-16", "dev-17"):
								rows.insert(-2, "TRAVEL X:0 Y:0 Z:0")
					elif line in ("BENCH LOWER", "BENCH DESCEND"):
						count = 160 if line == "BENCH DESCEND" else 40
						if self.release == "dev-08":
							rows.append(self.measure())
						rows.append(f"DONE STEPS {count} LOCKED RESET")
					else:
						rows += ["TOOL 20.3 C", "BED 20.0 C", "DONE HEAT US "+("370000" if line.endswith("NOZZLE") else "670000")+" LOCKED RESET"]
				if self.fail == "abort":
					rows[-1] = "ABORT STEPS 4 LOCKED RESET"
				elif self.fail == "count":
					rows[-1] = "DONE STEPS 41 LOCKED RESET"
				elif self.fail == "cancel":
					rows = rows[:rows.index("WAIT PANEL")+1]+["Error:Bench blocked CANCELLED"]
		for row in rows:
			self.input.extend([row[:1].encode(), b"", (row[1:]+"\r\n").encode()])
			if row == "START" and self.release in ("dev-09", "dev-10", "dev-11", "dev-12", "dev-13", "dev-14", "dev-15", "dev-16", "dev-17"):
				self.input.extend([b""]*(7000 if self.release in ("dev-11", "dev-12", "dev-13", "dev-14", "dev-15", "dev-16", "dev-17") else 810))

		if rows[-1].endswith(" LOCKED RESET") and self.fail != "short":
			self.input.append(None)

	def measure(self):
		return {
			"abort": "WINDOWS 4 SINGLE 0 MAXUS 2843 D10 8 GUARD LINK",
			"short-scan": "WINDOWS 159 SINGLE 1 MAXUS 1502 D10 0 GUARD OK",
			"wrong-scan": "WINDOWS 160 SINGLE 0 MAXUS 3012 D10 43 GUARD INPUT",
			"late": "WINDOWS 160 SINGLE 0 MAXUS 4000 D10 32 GUARD OK",
			"difference": "WINDOWS 160 SINGLE 14 MAXUS 2892 D10 51 GUARD OK",
			"too-many": "WINDOWS 160 SINGLE 161 MAXUS 2304 D10 8 GUARD OK",
			"zero": "WINDOWS 160 SINGLE 90 MAXUS 0 D10 11 GUARD OK",
		}.get(self.fail, "WINDOWS 160 SINGLE 23 MAXUS 2690 D10 23 GUARD OK")

	def run(self, action, release=None):
		session = Session(self, release=release or self.release, clock=lambda: self.now, pause=self.advance, report=lambda *args: None)
		session.run(action)


def stopped_status():
	# After a panel cancellation the Q5 reports a complete lock record
	# with a latched stop. No stopped or damaged reply permits a request.
	class Stopped(Transport):
		def request(self, cmd):
			self.seen.append(cmd)
			return self.status if cmd == "STATUS" else super().request(cmd)

	for status, expected in (
		("STOPPED HEAT:LOCKED MOTION:LOCKED WRITES:OFF", "Controller stopped with heat and motion locked. Reset required."),
		("STOPPED", "Diagnostic lock report missing"),
		("STOPPED HEAT:LOCKED MOTION:ON WRITES:OFF", "Diagnostic lock report missing"),
	):
		wire = Stopped(release="dev-14")
		wire.status, wire.seen = status, []
		try:
			wire.run("reference")
		except UpdateError as error:
			require(str(error) == expected, str(error))
			require(wire.seen == ["Q5?", "M115", "STATUS"], wire.seen)
			require(not wire.actions and not wire.pulses and not wire.resets, status)
		else:
			raise AssertionError(status)
	print("PASS stopped and incomplete status reports refused before any action")


def run():
	stopped_status()
	for action in ("check", "preview", "timer", "lower", "nozzle", "bed"):
		wire = Transport()
		wire.run(action)
		require(bool(wire.actions) == (action in TOOLS), action)
		require(bool(wire.pulses) == (action in ("lower", "nozzle", "bed")), action)
		require(len(wire.actions) == wire.resets <= 1 and wire.timeout == .25, action)
		require(not wire.input and (not wire.actions or wire.now > 7), "Incomplete restart")
	failures = ("trial", "stop", "changed", "power", "block", "flag", "short", "timeout",
		"abort", "count", "cancel", "no-app", "wrong-id", "unlock", "bad-app", "silent")
	for fail in failures:
		wire = Transport(fail)
		try:
			wire.run("lower")
		except (UpdateError, TimeoutError):
			require(wire.timeout == .25 and len(wire.actions) <= 1, fail)
			if fail in ("trial", "stop", "power", "block", "flag"):
				require(not wire.actions, fail)
		else:
			raise AssertionError(fail)
	for action in ("check", "preview", "watch", "descend"):
		wire = Transport(release="dev-07")
		wire.run(action)
		require(bool(wire.actions) == (action in ACTIONS["dev-07"]), action)
		require(bool(wire.pulses) == (action == "descend"), action)
		require(len(wire.actions) == wire.resets <= 1 and not wire.input, action)
	for fail in failures:
		wire = Transport(fail, "dev-07")
		try:
			wire.run("descend")
		except (UpdateError, TimeoutError):
			require(wire.timeout == .25 and len(wire.actions) <= 1, fail)
			if fail in ("trial", "stop", "power", "block", "flag"):
				require(not wire.actions, fail)
		else:
			raise AssertionError(fail)
	for action in ("check", "preview", "watch", "descend", "sense"):
		wire = Transport(release="dev-08")
		wire.run(action)
		require(bool(wire.actions) == (action in ACTIONS["dev-08"]), action)
		require(bool(wire.pulses) == (action == "descend"), action)
		require(wire.resets == int(action in ("watch", "descend")) and not wire.input, action)
	bad = ("late", "too-many", "difference", "zero", "wrong-scan", "short-scan")
	for action, cases in (("descend", failures+bad+("skip-scan",)), ("sense", bad)):
		for fail in cases:
			wire = Transport(fail, "dev-08")
			try:
				wire.run(action)
			except (UpdateError, TimeoutError):
				require(wire.timeout == .25 and len(wire.actions) <= 1, fail)
				if fail in ("trial", "stop", "power", "block", "flag"):
					require(not wire.actions, fail)
				if action == "sense" or fail == "skip-scan":
					require(not wire.pulses and not wire.resets, fail)
				if fail == "abort":
					require(wire.resets == 1 and not wire.input, "Missed restart after stopped move")
			else:
				raise AssertionError(fail)
	checked = 0
	for release in ("dev-09", "dev-10", "dev-11", "dev-12", "dev-13", "dev-14", "dev-15", "dev-16", "dev-17"):
		for action in ("check", "preview", "watch", "reference", "sense"):
			wire = Transport(release=release)
			wire.run(action)
			require(bool(wire.actions) == (action in ACTIONS[release]), action)
			require(bool(wire.pulses) == (action == "reference"), action)
			require(wire.resets == int(action in ("watch", "reference")) and not wire.input, action)
			if action == "reference":
				require(len(wire.actions) == 1 and wire.pulses[-1]-wire.pulses[0] >= (104 if release in ("dev-11", "dev-12", "dev-13", "dev-14", "dev-15", "dev-16", "dev-17") else 12),
					"Homing heartbeat stopped early")
				require(max(b-a for a, b in zip(wire.pulses, wire.pulses[1:])) < .1, "Excessive heartbeat gap")
		reference_faults = failures+("skip-scan", "range", "retract", "repeat", "order", "align",
			"intervals", "late", "wrong-scan", "groups", "limit", "trim", "settings", "switch", "last-switch")
		reference_faults += ("skew",) if release == "dev-09" else ("range-y", "range-z", "zero-seek")
		if release in ("dev-13", "dev-14", "dev-15", "dev-16", "dev-17"):
			reference_faults += ("travel", "length", "space", "lift")
		if release in ("dev-12", "dev-13", "dev-14", "dev-15", "dev-16", "dev-17"):
			Transport("bounce", release).run("reference")
			reference_faults += ("settle",)
		checked += len(reference_faults)
		for fail in reference_faults:
			wire = Transport(fail, release)
			try:
				wire.run("reference")
			except (UpdateError, TimeoutError):
				require(wire.timeout == .25 and len(wire.actions) <= 1, fail)
				if fail in ("trial", "stop", "power", "block", "flag", "switch", "settings", "trim", "length", "space"):
					require(not wire.actions, fail)
				if fail in ("limit", "abort", "last-switch", "lift"):
					require(wire.resets == 1 and not wire.input, fail)
			else:
				raise AssertionError(fail)
	for expected in ACTIONS:
		for actual in ACTIONS:
			for action in set().union(*ACTIONS.values()):
				if actual == expected and action in ACTIONS[expected]:
					continue
				wire = Transport(release=actual)
				try:
					wire.run(action, release=expected)
				except UpdateError:
					require(not wire.actions and not wire.pulses, action)
				else:
					raise AssertionError((expected, actual, action))
	print("PASS bench clients, split replies, 61 original and", checked,
		"homing faults, no repeated or cross-build action")


if __name__ == "__main__":
	run()
