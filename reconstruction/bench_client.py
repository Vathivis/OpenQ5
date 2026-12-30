# /// script
# requires-python = ">=3.15"
# dependencies = ["pyserial==3.5"]
# ///
"""Status and single supervised checks for a selected OpenQ5 bench build."""
from argparse import ArgumentParser
import re
import time

import usb_client as usb
from usb_client import UpdateError, require

TOOLS = ("timer", "lower", "nozzle", "bed")
ACTIONS = {"dev-03": TOOLS, "dev-07": ("watch", "descend"), "dev-08": ("watch", "descend", "sense")}
SUCCESS = "COLD INPUTS OPEN SETTINGS OK SD OK"
COLD = re.compile(r"ok T:(-?[0-9]+\.[0-9]) /0\.0 B:(-?[0-9]+\.[0-9]) /0\.0 @:0 B@:0")
READS = ("M105", "M119", "M503", "SETTINGS?", "SWITCHES?", "UART?", "BENCH?", "RESET?", "PATH?")


def check_scan(row):
	m = re.fullmatch(r"WINDOWS 160 SINGLE ([0-9]+) MAXUS ([0-9]+) D10 ([0-9]+) GUARD OK", row)
	require(m is not None, "Cold input check failed or incomplete")
	single, elapsed, diff = map(int, m.groups())
	require(single <= 160 and 0 < elapsed < 4000 and diff <= 50, "Cold input check outside limits")


class Session:
	def __init__(self, link, *, release="dev-03", clock=time.monotonic, pause=time.sleep, report=print):
		require(release in ACTIONS, "Unknown bench application")
		self.release = release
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
			line.extend(block)
			require(len(line) <= 156, "Reply too long")
			if line.endswith(b"\n"):
				row = line.decode("ascii").strip()
				require(row and not row.startswith(("ERR", "Error:")), row or "Empty reply")
				return row
		raise TimeoutError("Missing or incomplete reply")

	def query(self, command):
		require(command in READS, "Unknown query")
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

	def idle(self):
		t, b = self.query("M105")
		require(12 <= t <= 32 and 12 <= b <= 32 and abs(t-b) <= 5, "Start with a cold printer")
		self.report(f"Cold nozzle {t:.1f} C, bed {b:.1f} C. Both targets and power reports are zero.")
		rows = self.query("BENCH?")
		require(rows == ["CHECKING LOCKED", SUCCESS], "Preflight did not pass")
		self.report(rows[-1])

	def once(self, test):
		require(test in ACTIONS[self.release], "Unknown bench test")
		# Never retry an action, even after a timeout. No heartbeat for
		# the timer-only reset or until the panel requests a decision.
		self.link.send("BENCH "+test.upper())
		end = self.clock()+12
		require(self.read_line(end) == "CHECKING LOCKED", "Test did not start locked")
		row = self.read_line(end)
		if test in ("timer", "watch"):
			require(row == "DONE TIMER 0 LOCKED RESET", "Timer did not start")
			return row
		if self.release == "dev-08":
			require(row == "SAMPLING LOCKED", "Missing locked sampling check")
			row = self.read_line(end)
			if row.startswith("WINDOWS "):
				self.report(row)
			if test == "sense":
				check_scan(row)
				require(self.read_line(end) == "ok", "Missing scan confirmation")
				return row
		require(row == "WAIT PANEL", "Missing panel confirmation")
		self.report("Waiting for the local hold and release. Touch CANCEL to stop.")
		self.due = self.clock()
		end = self.clock()+32
		before = [self.read_line(end, True), self.read_line(end, True)]
		require(before[0].startswith("TOOL ") and before[1].startswith("BED "), "Missing sensor reports")
		require(self.read_line(end, True) == "START", "No start report")
		self.report("Before", *before)
		end = self.clock()+3
		row = self.read_line(end, True)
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
		self.report("After restart nozzle and bed", *self.query("M105"))

	def run(self, action):
		require(action in ("check", "preview", *ACTIONS[self.release]), "Invalid action for selected build")
		image = self.identify()
		self.report("Confirmed "+self.release.upper(), image.fields())
		self.idle()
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
		timeout = self.link.port.timeout
		try:
			self.link.port.timeout = 0.015
			row = self.once(action)
		finally:
			self.link.port.timeout = timeout
		if action == "sense":
			self.identify(image)
			self.idle()
			return
		self.report(row)
		self.check_reset(image)
		require(row.startswith("DONE "), "Test stopped before completion")
		if action in ("nozzle", "bed"):
			for _ in range(20):
				self.pause(1)
				t, b = self.query("M105")
				self.report(f"After pulse T:{t:.1f} B:{b:.1f} C")
				require(10 <= t <= 35 and 10 <= b <= 35, "Unexpected reading. Switch off and inspect the printer")
		self.identify(image)


def main():
	import serial
	from serial.tools.list_ports import comports
	parser = ArgumentParser(description=__doc__, allow_abbrev=False)
	parser.add_argument("action", choices=("check", "preview", *TOOLS, *ACTIONS["dev-08"]))
	parser.add_argument("--release", choices=tuple(ACTIONS), default="dev-03")
	parser.add_argument("--port", required=True)
	args = parser.parse_args()
	if args.action not in ("check", "preview", *ACTIONS[args.release]):
		parser.error("Action not available in the selected build")
	ports = [p for p in comports() if p.device.casefold() == args.port.casefold()
		and (p.vid, p.pid) == (0x1a86, 0x7523)]
	require(len(ports) == 1, "Q5 serial adapter unavailable")
	port = serial.Serial(port=None, baudrate=115200, timeout=0.25, write_timeout=1)
	port.dtr = port.rts = False
	port.port = ports[0].device
	with port:
		time.sleep(4)
		port.reset_input_buffer()
		Session(usb.SerialLink(port), release=args.release, report=lambda *args: print(*args, flush=True)).run(args.action)


if __name__ == "__main__":
	try:
		main()
	except (UpdateError, OSError, UnicodeError, KeyboardInterrupt) as error:
		raise SystemExit(f"Stopped. Check the printer before another request. {error}") from error
