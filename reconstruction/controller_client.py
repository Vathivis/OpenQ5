# /// script
# requires-python = ">=3.15"
# dependencies = ["pyserial==3.5"]
# ///
"""Check the output-locked examples on DEV-04 through DEV-13. No file or print command."""
from argparse import ArgumentParser
from dataclasses import dataclass
from pathlib import Path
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


# Match only controller releases that have an explicit USB identity.
CONTROLLERS = {f"dev-{n:02}": n for n in range(4, 14)}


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


@dataclass(frozen=True)
class Timing:
	name: str
	status: str
	events: int
	interrupts: int
	elapsed_us: int
	late_us: int
	isr_us: int
	steps: tuple[int, ...]
	refills: int
	samples: int
	fault: int


def timing(rows):
	require(len(rows) == 4, "Unexpected timing report")
	head = re.fullmatch(r"TIMING ONLY (FAST|PATH|ARC) / (.+)", rows[0])
	require(head is not None, "Unexpected timing source")
	fields = numbers(r"EVENTS (\d+) IRQ (\d+) US (\d+) LATE (\d+) ISR (\d+)", rows[1])
	steps = numbers(r"MODEL STEPS XYZE (\d+) (\d+) (\d+) (\d+)", rows[2])
	detail = numbers(r"REFILLS (\d+) SAMPLES (\d+) FAULT (\d+)", rows[3])
	return Timing(*head.groups(), *fields, steps, *detail)


def snapshot(t, limit):
	# These three fixed paths need one compare per event. No wait is split.
	require(t.interrupts == t.events <= limit and not t.fault and t.steps[3] == 0
		and max(t.steps) <= t.events, "Inconsistent live timing report")
	if t.name == "FAST":
		require(t.steps[:3] == (t.events,)*3, "Inconsistent vertical step counts")


def measure(command, action, report, clock, pause, *, coherent=False):
	expect = {
		"path": (782, 723927, (775, 660, 389, 0)),
		"fast": (3200, 848440, (3200, 3200, 3200, 0)),
		"arc": (1110, 1190464, (768, 706, 740, 0)),
	}
	events, duration, steps = expect[action]
	initial = timing(command("TIMING?"))
	require(initial.status != "RUNNING", "A timing check is already active")
	require(command("TIMING "+action.upper()) == ["TIMING ONLY QUEUED"], "Timing request refused")
	end = clock()+15
	while clock() < end:
		pause(.25)
		t = timing(command("TIMING?"))
		report(t)
		require(t.name == action.upper(), "Timing source changed")
		if t.status == "RUNNING":
			if coherent:
				snapshot(t, events)
			continue
		require(t.status == "COMPLETE" and not t.fault and t.steps == steps,
			"Timing did not complete as expected")
		require(t.interrupts == t.events == events and t.samples >= 3 and t.refills > 0,
			"Incomplete timing report")
		require(t.late_us <= 50 and duration <= t.elapsed_us <= duration+250,
			"Unexpected timer deadline")
		return t
	raise TimeoutError("Timing check did not finish")


def run(link, action, *, grid=None, rim=0, report=print, clock=time.monotonic, pause=time.sleep):
	require(action in ("status", "gains", "demo", "grid", "path", "fast", "arc"), "Unknown preview request")
	require((grid is None and not rim) or (action == "grid" and type(grid) is int and
		5 <= grid <= 13 and type(rim) is int and rim in (0, 89)), "Invalid preview grid")
	request = "SIM "+action.upper()
	if grid is not None:
		request = f"SIM PROFILE grid={grid}"+(" rim=89" if rim else "")
	mode, image, state = usb.info(link)
	release = usb.identify(image)
	require(mode == "APP" and state == "OK" and release in CONTROLLERS,
		"Expected confirmed DEV-04 through DEV-13")
	require(release != "dev-04" or (grid is None and action not in ("path", "fast", "arc")),
		"Select DEV-05 or later for this check")
	require(action != "arc" or CONTROLLERS[release] >= 6, "Select DEV-06 or later for this check")
	usb.healthy(link, image, trial=True)
	report(release.upper(), image.fields())
	reader = Session(link, clock=clock, pause=pause)

	def temperatures():
		nozzle, bed = reader.query("M105")
		report(f"Q5 T:{nozzle:.1f} B:{bed:.1f} C. Both targets and power reports are zero.")

	def command(line):
		require(line in ("SIM?", "SIM DEMO", "SIM GRID", "SIM RESUME", "HEATCFG?", "TIMING?",
			"TIMING PATH", "TIMING FAST", "TIMING ARC", "TIMING AGE?") or (grid is not None and line == request), "Unexpected request")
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
	# SIM? is unavailable during a timing run. Leave any active test alone.
	current = None
	if action == "status" and release != "dev-04":
		last = timing(command("TIMING?"))
		report(last)
		if CONTROLLERS[release] >= 7:
			report(*command("TIMING AGE?"))
		if last.status == "RUNNING":
			current = last
	if current is None:
		current = result(command("SIM?"))
		report(current)
	if action != "status":
		require(current.state not in (1, 2), "A preview is already in progress")
	if action in ("path", "fast", "arc"):
		current = measure(command, action, report, clock, pause, coherent=CONTROLLERS[release] >= 6)
		if CONTROLLERS[release] >= 7:
			ages = command("TIMING AGE?")
			report(*ages)
			require(len(ages) == 1, "Missing sample time report")
			gap, read, serial = numbers(r"SAMPLE GAP US (\d+) READ US (\d+) DURING IO (\d+)", ages[0])
			require(95000 <= gap <= 125000 and read <= gap and serial <= current.samples,
				"Unexpected sensor timing")
	if action == "gains":
		rows = command("HEATCFG?")
		require(len(rows) == 4 and rows[:2] == ["EEPROM CHECKING", "SAVED ONLY / OUTPUTS LOCKED"],
			"Unexpected heater profile report")
		for prefix, row in zip(("TOOL", "BED"), rows[2:]):
			numbers(prefix+r" MODE (\d+) MAX (\d+) PID X1000 (\d+) (\d+) (\d+)", row)
			report(row)
	if action in ("demo", "grid"):
		start = clock()
		expected = "DEMO JOB" if action == "demo" else "G33 SURVEY"
		if grid is not None:
			expected = f"GRID {grid}X{grid} RIM {rim}"
			before = reader.query("M503")
		require(command(request) == ["SIM ONLY QUEUED"], "Did not queue a simulation")
		previous = None
		resumed = False
		next_read = start
		while True:
			require(clock()-start < 600, "Simulation timeout")
			current = result(command("SIM?"))
			require(current.name == expected,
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
		elif grid is not None:
			require(current.contacts == grid*grid and (current.commands, current.consumed, current.steps[3]) == (2, 8, 0),
				"Incomplete temporary survey")
			after = reader.query("M503")
			report("Card profile before and after the simulation", before, after)
			require(before == after, "Active card profile changed during simulation")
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
	stats = reader.query("UART?")
	report(*stats)
	require(len(stats) == 1 and re.fullmatch(r"UART RX:\d+ ERR:0 DROP:0", stats[0]),
		"Serial errors or dropped bytes. Check the link.")
	return current


def grid_profile(data):
	# Match firmware/f103/profile.c on the original bytes. Only the two
	# numbers can reach the serial request. Never forward a line from disk.
	require(1 <= len(data) <= 128, "Q5.CFG must contain 1 through 128 bytes")
	fields = {}
	for line in data.replace(b"\r\n", b"\n").removesuffix(b"\n").split(b"\n"):
		pair = re.fullmatch(rb"(grid|rim)=([0-9]+)", line)
		require(pair is not None, "Use only grid and optional rim, one setting per line")
		key, value = pair.groups()
		require(key not in fields, "Duplicate Q5.CFG setting")
		fields[key] = int(value)
	require(5 <= fields.get(b"grid", 0) <= 13, "Q5.CFG needs grid=5 through grid=13")
	require(b"rim" not in fields or fields[b"rim"] == 89, "Use rim=89 or omit rim")
	return fields[b"grid"], fields.get(b"rim", 0)


def options(argv=None):
	parser = ArgumentParser(description=__doc__, allow_abbrev=False)
	parser.add_argument("action", choices=("status", "gains", "demo", "grid", "path", "fast", "arc"))
	parser.add_argument("--port", required=True)
	parser.add_argument("--grid", type=int, choices=range(5, 14), help="Temporary grid size for DEV-05 or later")
	parser.add_argument("--rim", type=int, choices=(0, 89), help="Optional second ring in mm")
	parser.add_argument("--profile", type=Path, help="Read a local Q5.CFG for one temporary grid simulation")
	args = parser.parse_args(argv)
	if args.profile is not None:
		require(args.action == "grid" and args.grid is None and args.rim is None,
			"Use --profile only with grid and without --grid or --rim")
		with args.profile.open("rb") as file:
			args.grid, args.rim = grid_profile(file.read(129))
	elif args.rim is None:
		args.rim = 0
	require((args.grid is None and not args.rim) or (args.action == "grid" and args.grid is not None),
		"Use --grid only with grid, and --rim with an explicit size")
	return args


def main():
	# Reject a bad file before listing adapters or opening a port.
	args = options()
	import serial
	from serial.tools.list_ports import comports
	ports = [p for p in comports() if p.device.casefold() == args.port.casefold()
		and (p.vid, p.pid) == (0x1a86, 0x7523)]
	require(len(ports) == 1, "Q5 serial adapter unavailable")
	port = serial.Serial(port=None, baudrate=115200, timeout=0.25, write_timeout=1)
	port.dtr = port.rts = False
	port.port = ports[0].device
	with port:
		time.sleep(4)
		port.reset_input_buffer()
		run(usb.SerialLink(port), args.action, grid=args.grid, rim=args.rim, report=lambda *args: print(*args, flush=True))


if __name__ == "__main__":
	try:
		main()
	except (UpdateError, OSError, UnicodeError, KeyboardInterrupt) as error:
		raise SystemExit(f"Stopped. Check the printer before another request. {error}") from error
