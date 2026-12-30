"""Exercise the PC safety checks with a scripted transport, without pyserial."""
from collections import deque

from bench_client import Session, SUCCESS, TOOLS, UpdateError, require
import usb_client as usb


class Transport:
	def __init__(self, fail=""):
		self.port = self
		self.now, self.timeout, self.fail = 0.0, 0.25, fail
		self.input = deque()
		self.pulses, self.actions = [], []
		self.resets = 0

	def advance(self, span):
		self.now += span

	def reset_input_buffer(self):
		require(not self.input, "Unexpected bytes at reset")
		self.resets += 1

	def request(self, cmd):
		release = usb.RELEASES["dev-03"]
		if cmd == "Q5?":
			state = "TRIAL" if self.fail == "trial" else "OK"
			seq = 6 if self.resets and self.fail == "changed" else 5
			return f"OQ5/1 APP A {seq:08X} {release.length:08X} {release.crcs['A']:08X} {state}"
		return {"M115": release.identity, "STATUS": "STOPPED" if self.fail == "stop" else usb.LOCKS,
			"CHECK?": "READY LOCKED ADC:OK PANEL:OK"}[cmd]

	def write(self, data):
		require(data == b"." and self.timeout == .015, "Only heartbeats during the panel test")
		self.pulses.append(self.now)
		return int(self.fail != "short")

	def read_until(self, sep, limit):
		require(sep == b"\n" and limit == 156, "Read framing")
		self.advance(self.timeout if not self.input else .01)
		return self.input.popleft() if self.input else b""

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
			require(line in {"BENCH "+v.upper() for v in TOOLS}, "Unexpected action")
			self.actions.append(line)
			rows = ["CHECKING LOCKED"]
			if line == "BENCH TIMER":
				rows.append("DONE TIMER 0 LOCKED RESET")
			else:
				rows.append("WAIT PANEL")
				if self.fail != "timeout":
					rows += ["TOOL 20.1 C", "BED 19.9 C", "START"]
					if line == "BENCH LOWER":
						rows.append("DONE STEPS 40 LOCKED RESET")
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

	def run(self, action):
		session = Session(self, clock=lambda: self.now, pause=self.advance, report=lambda *args: None)
		session.run(action)


def run():
	for action in ("check", "preview", "timer", "lower", "nozzle", "bed"):
		wire = Transport()
		wire.run(action)
		require(bool(wire.actions) == (action in TOOLS), action)
		require(bool(wire.pulses) == (action in ("lower", "nozzle", "bed")), action)
		require(len(wire.actions) == wire.resets <= 1 and wire.timeout == .25, action)
	for fail in ("trial", "stop", "changed", "power", "block", "flag", "short", "timeout", "abort", "count", "cancel"):
		wire = Transport(fail)
		try:
			wire.run("lower")
		except (UpdateError, TimeoutError):
			require(wire.timeout == .25 and len(wire.actions) <= 1, fail)
			if fail in ("trial", "stop", "power", "block", "flag"):
				require(not wire.actions, fail)
		else:
			raise AssertionError(fail)
	print("PASS PC checks, six modes, split replies, eleven faults and no repeated action")


if __name__ == "__main__":
	run()
