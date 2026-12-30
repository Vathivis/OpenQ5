# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Run the native ARM components and complete simulated jobs without hardware."""
from argparse import ArgumentParser
from importlib import import_module
from time import monotonic

TESTS = ("survey", "delta", "path", "gcode", "travel", "homing", "temperature", "saved_heat",
	"feed", "executor", "pulse_queue", "program_file", "level", "g33", "preview")


def run(board=False, controller=False):
	start = monotonic()
	for n, name in enumerate(TESTS, 1):
		print(f"[{n}/{len(TESTS)}] {name}", flush=True)
		import_module("native_"+name+"_test").run()
	if board:
		from bench_client_test import run as client
		from firmware_test import images, verify
		from usb_client import validate
		client()
		raw, slots, names = images(True)
		for name, data in slots.items():
			validate(name, data, "dev-03")
		verify(raw, slots, names)
	if controller:
		from controller_client_test import verify as client_tests
		from controller_test import verify as controller_tests
		from firmware_f103 import images
		from usb_client import validate
		raw, slots, names = images(True, controller=True)
		for name, data in slots.items():
			validate(name, data, "dev-04")
		controller_tests(raw, slots, names)
		client_tests(raw, names)
	print(f"PASS {len(TESTS)} native groups, DEV-03 {board}, DEV-04 {controller}, {monotonic()-start:.1f} s")


if __name__ == "__main__":
	parser = ArgumentParser(description=__doc__, allow_abbrev=False)
	parser.add_argument("--board", action="store_true", help="also rebuild and emulate both reviewed DEV-03 slots")
	parser.add_argument("--controller", action="store_true", help="also emulate DEV-04 and its PC preview client")
	args = parser.parse_args()
	run(args.board, args.controller)
