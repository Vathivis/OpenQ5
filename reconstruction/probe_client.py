# /// script
# requires-python = ">=3.15"
# dependencies = ["pyserial==3.5"]
# ///
"""Observe one hand-operated probe contact on a cold DEV-14, DEV-15, DEV-16 or DEV-17. No bench action or motion."""
from argparse import ArgumentParser
import re
import time

from bench_client import CLEAR, Session
from usb_client import SerialLink, UpdateError, require

ACTIVE = "PROBE PA11  LOW   ACTIVE"


def counts(session):
	history = session.query("SWITCHES?")
	require(len(history) == 4, "Missing switch history")
	rows = []
	for name, row in zip(("X", "Y", "Z", "PROBE"), history):
		m = re.fullmatch(name+r" (OPEN|ACTIVE) HITS ([0-9]+)  RELEASES ([0-9]+)", row)
		require(m and (name == "PROBE" or m[1] == "OPEN"), "Unexpected switch history")
		rows.append((m[1] == "ACTIVE", int(m[2]), int(m[3])))
	return rows[:3], rows[3]


def snapshot(session):
	raw = session.query("M119")
	require(len(raw) == 4 and raw[:3] == CLEAR[:3], "Check the three upper switches")
	require(raw[3] in (CLEAR[3], ACTIVE), "Unexpected PA11 level or polarity")
	towers, state = counts(session)
	return towers, raw[3] == ACTIVE, state


def cold(session):
	nozzle, bed = session.query("M105")
	require(12 <= nozzle <= 32 and 12 <= bed <= 32 and abs(nozzle-bed) <= 5, "Start with a cold printer")


def observe(session):
	require(session.release in ("dev-14", "dev-15", "dev-16", "dev-17"), "Expected DEV-14, DEV-15, DEV-16 or DEV-17")
	image = session.identify()
	cold(session)
	towers, raw, start = snapshot(session)
	require(not raw and not start[0], "Start with the probe released")
	_, hits, releases = start
	pressed = True, hits+1, releases
	clear = False, hits+1, releases+1
	session.report("Press the probe switch by hand. Hold it until the release message.")
	deadline = session.clock()+60
	previous = start
	for expected in (pressed, clear):
		while session.clock() < deadline:
			session.pause(0.1)
			current, raw, state = snapshot(session)
			require(session.clock() < deadline, "Probe check timed out")
			require(current == towers, "A tower input changed")
			require(state in (previous, expected), "Missed, repeated or reset probe count")
			# The background filter needs two matching samples. Wait until
			# the pin level and the stable count describe the same contact.
			if state == expected and raw == state[0]:
				break
		else:
			raise UpdateError("No complete contact and release within 60 seconds")
		previous = expected
		if expected == pressed:
			session.report("PA11 low, contact recorded. Release the probe switch.")
	session.identify(image)
	cold(session)
	# The inputs can change during the closing identity and temperature
	# queries. End on the raw pins because the counters lag by two samples.
	require(counts(session) == (towers, clear), "Switch counts changed during the final checks")
	require(session.query("M119") == CLEAR, "An input was active at the final check")
	session.report("Observed PA11 low then high and one new filtered contact and release. No tower change observed.")
	return hits+1, releases+1


def main():
	import serial
	from serial.tools.list_ports import comports
	parser = ArgumentParser(description=__doc__, allow_abbrev=False)
	parser.add_argument("--port", required=True, help="Q5 CH340 port")
	parser.add_argument("--release", choices=("dev-14", "dev-15", "dev-16", "dev-17"), default="dev-14")
	args = parser.parse_args()
	found = [p for p in comports() if p.device.casefold() == args.port.casefold()
		and (p.vid, p.pid) == (0x1a86, 0x7523)]
	require(len(found) == 1, "Q5 adapter unavailable")
	port = serial.Serial(port=None, baudrate=115200, timeout=0.25, write_timeout=1)
	port.dtr = port.rts = False
	port.port = found[0].device
	with port:
		time.sleep(4)
		port.reset_input_buffer()
		observe(Session(SerialLink(port), release=args.release, report=lambda *args: print(*args, flush=True)))


if __name__ == "__main__":
	try:
		main()
	except (UpdateError, OSError, UnicodeError, KeyboardInterrupt) as error:
		raise SystemExit(f"Probe input check stopped. {error}") from error
