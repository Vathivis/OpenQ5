"""Exercise the PC safety checks with a scripted transport, without pyserial."""
from collections import deque

from bench_client import ACTIONS, Session, SUCCESS, TOOLS, UpdateError, require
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
		elif line in ("UART?", "M119", "M503", "SWITCHES?"):
			rows = ["Open", "ok"]
		else:
			require(line in {"BENCH "+v.upper() for v in ACTIONS[self.release]}, "Unexpected action")
			self.actions.append(line)
			rows = ["CHECKING LOCKED"]
			if line in ("BENCH TIMER", "BENCH WATCH"):
				rows.append("DONE TIMER 0 LOCKED RESET")
			else:
				rows.append("WAIT PANEL")
				if self.fail != "timeout":
					rows += ["TOOL 20.1 C", "BED 19.9 C", "START"]
					if line in ("BENCH LOWER", "BENCH DESCEND"):
						count = 160 if line == "BENCH DESCEND" else 40
						rows.append(f"DONE STEPS {count} LOCKED RESET")
					else:
						rows += ["TOOL 20.3 C", "BED 20.0 C", "DONE HEAT US "+("370000" if line.endswith("NOZZLE") else "670000")+" LOCKED RESET"]
				if self.fail == "abort":
					rows[-1] = "ABORT STEPS 4 LOCKED RESET"
				elif self.fail == "count":
					rows[-1] = "DONE STEPS 41 LOCKED RESET"
				elif self.fail == "cancel":
					rows = rows[:2]+["Error:Bench blocked CANCELLED"]
		for row in rows:
			self.input.extend([row[:1].encode(), b"", (row[1:]+"\r\n").encode()])

		if rows[-1].endswith(" LOCKED RESET") and self.fail != "short":
			self.input.append(None)

	def run(self, action, release=None):
		session = Session(self, release=release or self.release, clock=lambda: self.now, pause=self.advance, report=lambda *args: None)
		session.run(action)


def run():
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
	for expected, other in (("dev-03", "dev-07"), ("dev-07", "dev-03")):
		for actual, actions in ((expected, ACTIONS[other]), (other, ACTIONS[expected])):
			for action in actions:
				wire = Transport(release=actual)
				try:
					wire.run(action, release=expected)
				except UpdateError:
					require(not wire.actions and not wire.pulses, action)
				else:
					raise AssertionError((expected, actual, action))
	print("PASS PC checks on DEV-03 and DEV-07, split replies, 32 faults and no repeated or cross-build action")


if __name__ == "__main__":
	run()
