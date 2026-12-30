# /// script
# requires-python = ">=3.15"
# dependencies = ["pyserial==3.5"]
# ///
"""Inspect a locked DEV-04 or run one built-in simulation. No file or print command."""
from argparse import ArgumentParser
from dataclasses import dataclass
import re
import time

from bench_client import Session
import usb_client as usb
from usb_client import UpdateError, require


@dataclass(frozen=True)
class Result:
	name: str
	status: str
	state: int
	commands: int
	ticks: int
	ms: int
	contacts: int
	consumed: int
	steps: tuple[int, ...]
	fault: int
	detail: int


def numbers(pattern, text):
	match = re.fullmatch(pattern, text)
	require(match is not None, "Unexpected summary field")
	return tuple(int(v) for v in match.groups())


def result(rows):
	require(len(rows) == 4, "Unexpected line count")
	name, sep, status = rows[0].removeprefix("SIM ONLY ").partition(" / ")
	require(rows[0].startswith("SIM ONLY ") and name and sep and status, "Unexpected simulation title")
	info = numbers(r"STATE ([0-5]) COMMANDS (\d+) TICKS (\d+) MS (\d+) CONTACTS (\d+) BYTES (\d+)", rows[1])
	steps = numbers(r"SIM STEPS XYZE (\d+) (\d+) (\d+) (\d+)", rows[2])
	fault = numbers(r"FAULT (\d+) DETAIL (\d+)", rows[3])
	return Result(name, status, *info, steps, *fault)


def run(link, action, *, report=print, clock=time.monotonic, pause=time.sleep):
	require(action in ("status", "gains", "demo", "grid"), "Unknown preview request")
	mode, image, state = usb.info(link)
	require(mode == "APP" and state == "OK" and usb.identify(image) == "dev-04",
		"Expected confirmed DEV-04")
	usb.healthy(link, image, trial=True)
	report("DEV-04", image.fields())
	reader = Session(link, clock=clock, pause=pause)

	def temperatures():
		nozzle, bed = reader.query("M105")
		report(f"Q5 T:{nozzle:.1f} B:{bed:.1f} C. Both targets and power reports are zero.")

	def command(line):
		require(line in ("SIM?", "SIM DEMO", "SIM GRID", "SIM RESUME", "HEATCFG?"), "Unexpected request")
		link.send(line)
		end = clock()+15
		rows = []
		for _ in range(6):
			row = reader.read_line(end)
			if row == "ok":
				return rows
			rows.append(row)
		raise UpdateError("Unexpected reply length")

	temperatures()
	current = result(command("SIM?"))
	report(current)
	if action != "status":
		require(current.state not in (1, 2), "A preview is already in progress")
	if action == "gains":
		rows = command("HEATCFG?")
		require(len(rows) == 4 and rows[:2] == ["EEPROM CHECKING", "SAVED ONLY / OUTPUTS LOCKED"],
			"Unexpected heater profile report")
		for prefix, row in zip(("TOOL", "BED"), rows[2:]):
			numbers(prefix+r" MODE (\d+) MAX (\d+) PID X1000 (\d+) (\d+) (\d+)", row)
			report(row)
	if action in ("demo", "grid"):
		start = clock()
		require(command("SIM "+action.upper()) == ["SIM ONLY QUEUED"], "Did not queue a simulation")
		previous = None
		resumed = False
		next_read = start
		while True:
			require(clock()-start < 600, "Simulation timeout")
			current = result(command("SIM?"))
			require(current.name == ("DEMO JOB" if action == "demo" else "G33 SURVEY"),
				"Source changed. Left the current preview alone.")
			if current.status != previous or clock() >= next_read:
				report(current)
				temperatures()
				previous, next_read = current.status, clock()+10
			if current.state == 3:
				break
			if current.state == 2:
				# Continue only the M25 in our own built-in program.
				require(action == "demo" and not resumed and (current.commands, current.consumed) == (16, 148),
					"Unexpected pause. Left the current preview alone.")
				resumed = True
				require(command("SIM RESUME") == [], "Unexpected resume reply")
			else:
				require(current.state == 1, f"Simulation ended early. {current}")
			pause(.5)
		require(current.status == "COMPLETE" and not current.fault and not current.detail, "Simulation fault")
		if action == "demo":
			require((current.commands, current.consumed, current.contacts) == (24, 217, 0)
				and all(current.steps) and resumed, "Incomplete demo")
		else:
			profile = reader.query("M503")
			require(len(profile) == 1, "Missing grid profile")
			report(profile[0])
			match = re.fullmatch(r"Q5 grid=(\d+) rim=(0|89) source=(DEFAULT|Q5\.CFG)", profile[0])
			require(match and 5 <= int(match[1]) <= 13 and current.contacts == int(match[1])**2
				and (current.commands, current.consumed, current.steps[3]) == (2, 8, 0), "Incomplete survey")
		report(f"Elapsed {clock()-start:.1f} s")
	require(usb.info(link) == (mode, image, state), "Firmware changed during the check")
	usb.healthy(link, image, trial=True)
	temperatures()
	report(*reader.query("UART?"))
	return current


def main():
	import serial
	from serial.tools.list_ports import comports
	parser = ArgumentParser(description=__doc__, allow_abbrev=False)
	parser.add_argument("action", choices=("status", "gains", "demo", "grid"))
	parser.add_argument("--port", required=True)
	args = parser.parse_args()
	ports = [p for p in comports() if p.device.casefold() == args.port.casefold()
		and (p.vid, p.pid) == (0x1a86, 0x7523)]
	require(len(ports) == 1, "Q5 serial adapter unavailable")
	port = serial.Serial(port=None, baudrate=115200, timeout=0.25, write_timeout=1)
	port.dtr = port.rts = False
	port.port = ports[0].device
	with port:
		time.sleep(4)
		port.reset_input_buffer()
		run(usb.SerialLink(port), args.action, report=lambda *args: print(*args, flush=True))


if __name__ == "__main__":
	try:
		main()
	except (UpdateError, OSError, UnicodeError, KeyboardInterrupt) as error:
		raise SystemExit(f"Stopped. Check the printer before another request. {error}") from error
