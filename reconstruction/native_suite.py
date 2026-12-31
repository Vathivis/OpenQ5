# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Run the native ARM components and complete simulated jobs without hardware."""
from argparse import ArgumentParser
from importlib import import_module
from time import monotonic

TESTS = ("survey", "delta", "path", "arc", "gcode", "travel", "homing", "temperature", "saved_heat",
	"feed", "executor", "override", "pulse_queue", "pulse_clock", "program_file", "level", "g33", "preview", "slicer",
	"buffered", "correction", "extruder_origin", "rim", "retarget", "center")


def run(board=False, controller=False, timed=False, development=False, descent=False, sensing=False,
		reference=False, park=False, full_home=False, contact=False, two_pass=False, dev14=False, dev15=False, dev16=False, dev17=False):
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
	if timed:
		from timing_client_test import verify as client_tests
		from timing_test import verify as timing_tests
		from firmware_f103 import images
		from usb_client import validate
		raw, slots, names = images(True, timed=True)
		for name, data in slots.items():
			validate(name, data, "dev-05")
		timing_tests(raw, slots, names)
		client_tests(raw, names)
	if development:
		from development_test import snapshots, verify as development_tests
		from timing_client_test import verify as client_tests
		from firmware_f103 import images
		from usb_client import validate
		if timed:
			snapshots(raw, names, previous=True)
		raw, slots, names = images(True, revision=6)
		for name, data in slots.items():
			validate(name, data, "dev-06")
		development_tests(raw, slots, names)
		client_tests(raw, names, revision=6)
	if descent:
		from bench_client_test import run as client
		from descent_test import verify as descent_tests
		from timing_client_test import verify as client_tests
		from firmware_f103 import images
		from usb_client import validate
		if not board:
			client()
		raw, slots, names = images(True, revision=7)
		for name, data in slots.items():
			validate(name, data, "dev-07")
		descent_tests(raw, slots, names)
		client_tests(raw, names, revision=7)
	if sensing:
		from bench_client_test import run as client
		from sensing_test import verify as sensing_tests
		from timing_client_test import verify as client_tests
		from firmware_f103 import images
		from usb_client import validate
		if not board and not descent:
			client()
		raw, slots, names = images(True, revision=8)
		for name, data in slots.items():
			validate(name, data, "dev-08")
		sensing_tests(raw, slots, names)
		client_tests(raw, names, revision=8)
	if reference:
		from bench_client_test import run as client
		from firmware_f103 import images
		from reference_test import verify as reference_tests
		from timing_client_test import verify as client_tests
		from usb_client import validate
		if not board and not descent and not sensing:
			client()
		raw, slots, names = images(True, revision=9)
		for name, data in slots.items():
			validate(name, data, "dev-09")
		reference_tests(raw, slots, names)
		client_tests(raw, names, revision=9)
	if park:
		from bench_client_test import run as client
		from firmware_f103 import images
		from park_test import verify as park_tests
		from timing_client_test import verify as client_tests
		from usb_client import validate
		if not (board or descent or sensing or reference):
			client()
		raw, slots, names = images(True, revision=10)
		for name, data in slots.items():
			validate(name, data, "dev-10")
		park_tests(raw, slots, names)
		client_tests(raw, names, revision=10)
	if full_home:
		from bench_client_test import run as client
		from firmware_f103 import images
		from full_home_test import verify as home_tests, travel
		from timing_client_test import verify as client_tests
		from usb_client import validate
		if not (board or descent or sensing or reference or park):
			client()
		raw, slots, names = images(True, revision=11)
		for name, data in slots.items():
			validate(name, data, "dev-11")
		home_tests(raw, slots, names)
		travel(raw, names)
		travel(raw, names, missing=True)
		client_tests(raw, names, revision=11)
	if contact:
		from bench_client_test import run as client
		from contact_test import verify as contact_tests, replay
		from firmware_f103 import images
		from timing_client_test import verify as client_tests
		from usb_client import validate
		if not (board or descent or sensing or reference or park or full_home):
			client()
		raw, slots, names = images(True, revision=12)
		for name, data in slots.items():
			validate(name, data, "dev-12")
		contact_tests(raw, slots, names)
		replay(raw, names)
		client_tests(raw, names, revision=12)
	if two_pass:
		from bench_client_test import run as client
		from cold_window_test import verify as cold_windows
		from reference_boundary_test import verify as boundaries
		from two_pass_test import verify as two_pass_tests, travel
		from firmware_f103 import images
		from timing_client_test import verify as client_tests
		from usb_client import validate
		if not (board or descent or sensing or reference or park or full_home or contact):
			client()
		raw, slots, names = images(True, revision=13)
		for name, data in slots.items():
			validate(name, data, "dev-13")
		two_pass_tests(raw, slots, names)
		cold_windows(slots)
		boundaries(raw, slots, names)
		travel(raw, names)
		travel(raw, names, missing=True)
		client_tests(raw, names, revision=13)
	if dev14:
		from card_reset_test import verify as cards
		from firmware_f103 import images
		from grid_publication_test import verify as publication
		from panel_window_test import verify as panel
		from repeat_contact_test import verify as repeat_contacts
		from timing_trace_test import verify as timing
		from timing_client_test import verify as client_tests
		from two_pass_test import Prehome, PrehomeBoard, travel, verify_prehome
		from usb_client import validate
		prior = (raw, slots, names) if two_pass else images(True, revision=13)
		for name, data in prior[1].items():
			validate(name, data, "dev-13")
		candidate = images(True, revision=14)
		for name, data in candidate[1].items():
			validate(name, data, "dev-14")
		cards(prior, candidate)
		panel(prior, candidate)
		verify_prehome(*candidate)
		repeat_contacts(*candidate)
		for missing in (False, True):
			travel(candidate[0], candidate[2], missing, board=PrehomeBoard, motion=Prehome)
		client_tests(candidate[0], candidate[2], revision=14)
		timing(prior, 13)
		timing(candidate, 14)
		publication(*candidate)
	if dev15:
		from bench_client_test import run as client
		from center_board_test import verify as center_board
		from center_client_test import verify as center_client
		from firmware_f103 import images
		from probe_client_test import faults as probe_faults
		from usb_client import validate
		client()
		center_client()
		probe_faults("dev-15")
		candidate = images(True, revision=15)
		for name, data in candidate[1].items():
			validate(name, data, "dev-15")
		center_board(*candidate)
	if dev16:
		from bench_client_test import run as client
		from center_client_test import verify as center_client
		from firmware_f103 import images
		from grid_board_test import verify as grid_board
		from grid_client_test import verify as grid_client
		from grid_route_test import run as routes
		from native_grid_cycle_test import run as cycle
		from native_prepared_level_test import run as prepared
		from probe_client_test import faults as probe_faults
		from usb_client import validate
		if not dev15:
			client()
			center_client()
		grid_client()
		probe_faults("dev-16")
		routes()
		prepared()
		cycle()
		candidate = images(True, revision=16)
		for name, data in candidate[1].items():
			validate(name, data, "dev-16")
		grid_board(*candidate)
	if dev17:
		from bench_client_test import run as client
		from firmware_f103 import images
		from grid_board_test import HEIGHTS_10, verify_ten
		from grid_client_test import replay, verify as grid_client
		from grid_route_test import run as routes
		from native_repeat_grid_test import run as repeat_grid
		from probe_client_test import faults as probe_faults
		from repeat_center_board_test import verify as repeat_board
		from repeat_client_test import replay_center, verify as repeat_client
		from repeat_probe_test import run as repeat_probe
		from usb_client import validate
		if not dev15 and not dev16:
			client()
		if not dev16:
			grid_client()
			routes()
		repeat_probe()
		repeat_grid()
		repeat_client()
		probe_faults("dev-17")
		candidate = images(True, revision=17)
		for name, data in candidate[1].items():
			validate(name, data, "dev-17")
		replay_center(repeat_board(*candidate))
		replay(verify_ten(*candidate), tuple(HEIGHTS_10))
	print(f"PASS {len(TESTS)} native groups, DEV-03 {board}, DEV-04 {controller}, DEV-05 {timed}, "
		f"DEV-06 {development}, DEV-07 {descent}, DEV-08 {sensing}, DEV-09 {reference}, DEV-10 {park}, "
		f"DEV-11 {full_home}, DEV-12 {contact}, DEV-13 {two_pass}, DEV-14 {dev14}, DEV-15 {dev15}, DEV-16 {dev16}, "
		f"DEV-17 {dev17}, {monotonic()-start:.1f} s")


if __name__ == "__main__":
	parser = ArgumentParser(description=__doc__, allow_abbrev=False)
	parser.add_argument("--board", action="store_true", help="also rebuild and emulate both reviewed DEV-03 slots")
	parser.add_argument("--controller", action="store_true", help="also emulate DEV-04 and its PC preview client")
	parser.add_argument("--timed", action="store_true", help="also emulate DEV-05 and its timing client")
	parser.add_argument("--development", action="store_true", help="also emulate DEV-06 and its timing client")
	parser.add_argument("--descent", action="store_true", help="also emulate DEV-07 with modeled pins and no device")
	parser.add_argument("--sensing", action="store_true", help="also emulate DEV-08 with cold sensor bursts")
	parser.add_argument("--reference", action="store_true", help="also emulate DEV-09 on both slots with tower switches")
	parser.add_argument("--park", action="store_true", help="also emulate DEV-10 independent stops and a common 10 mm descent")
	parser.add_argument("--full-home", action="store_true", help="emulate DEV-11 from the bottom of the Q5 travel range")
	parser.add_argument("--contact", action="store_true", help="replay the DEV-11 last switch timing on DEV-12")
	parser.add_argument("--two-pass", action="store_true", help="check the DEV-13 origin and the first planned line")
	parser.add_argument("--dev14", action="store_true", help="check DEV-14 card checks, panel deadlines, homing, timer events and saved grids in the emulator")
	parser.add_argument("--dev15", action="store_true", help="check the DEV-15 center contact and the PC client without hardware")
	parser.add_argument("--dev16", action="store_true", help="check the DEV-16 route, complete cold grid and PC receiver without hardware")
	parser.add_argument("--dev17", action="store_true", help="check the two-contact center and 100-point grid without hardware")
	args = parser.parse_args()
	run(args.board, args.controller, args.timed, args.development, args.descent, args.sensing, args.reference, args.park, args.full_home, args.contact, args.two_pass, args.dev14, args.dev15, args.dev16, args.dev17)
