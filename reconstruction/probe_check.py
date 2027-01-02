# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Check probe logic and the PC client without emulating board peripherals."""
from argparse import ArgumentParser
from time import monotonic

import grid_client_test
import native_repeat_grid_test
import probe_client_test
import repeat_client_test
import repeat_probe_test


def run(*, dev18=False, dev19=False, dev20=False, dev21=False, dev22=False, dev23=False, dev24=False, dev25=False, dev26=False, dev27=False, dev28=False, dev29=False):
	start = monotonic()
	if dev22 or dev23 or dev24 or dev25 or dev26 or dev27 or dev28 or dev29:
		import relaxed_client_test
		import rings_client_test
		import rings_route_test

		revision = 29 if dev29 else 28 if dev28 else 27 if dev27 else 26 if dev26 else 25 if dev25 else 24 if dev24 else 23 if dev23 else 22
		rings_route_test.run(revision=revision)
		probe_client_test.faults("dev-22")
		relaxed_client_test.verify(revision=22)
		rings_client_test.verify()
		if revision >= 23:
			import clock72_client_test

			relaxed_client_test.verify(revision=revision)
			clock72_client_test.verify(revision=revision)
		if revision >= 25:
			import bed_control_test
			import bed_client_test

			bed_control_test.verify()
			bed_client_test.verify()
		if revision >= 26:
			import hotend_control_test
			import hotend_client_test

			hotend_control_test.verify()
			hotend_client_test.verify()
		if revision >= 27:
			import feed_control_test

			feed_control_test.verify()
		if dev28 or dev29:
			import warm_start_test

			warm_start_test.verify()
		if dev29:
			import long_feed_test

			long_feed_test.verify()
	elif dev20 or dev21:
		revision = 21 if dev21 else 20
		import fast_route_test
		import relaxed_client_test
		import relaxed_home_test

		relaxed_home_test.run(revision=revision)
		fast_route_test.run(revision=revision)
		relaxed_client_test.verify(revision=revision)
	elif dev19:
		import edge_board_test
		import edge_client_test
		import edge_geometry_test
		import fast_route_test

		edge_geometry_test.run()
		edge_board_test.limits()
		fast_route_test.run(revision=19)
		edge_client_test.verify()
	elif dev18:
		import fast_client_test
		import fast_route_test
		import fast_upgrade_test

		fast_route_test.run()
		fast_client_test.verify()
		fast_upgrade_test.verify()
	else:
		repeat_probe_test.run()
		native_repeat_grid_test.run()
		probe_client_test.faults("dev-17")
		grid_client_test.verify()
		repeat_client_test.verify()
	print(f"PASS probe checks in {monotonic()-start:.1f} s. No board peripherals, USB update or hardware test.")


if __name__ == "__main__":
	parser = ArgumentParser(description=__doc__, allow_abbrev=False)
	version = parser.add_mutually_exclusive_group()
	version.add_argument("--dev18", action="store_true", help="Check DEV-18 fast motion instead of DEV-17")
	version.add_argument("--dev19", action="store_true", help="Check DEV-19 cold sensors and homing after a grid stop")
	version.add_argument("--dev20", action="store_true", help="Check DEV-20 trims, settling, timing and PC reports")
	version.add_argument("--dev21", action="store_true", help="Check DEV-21 motion and one-minute PC approval")
	version.add_argument("--dev22", action="store_true", help="Check both survey routes, DMA replies and the 208-point export")
	version.add_argument("--dev23", action="store_true", help="Check the 72 MHz WATCH readback and retained surveys and DMA")
	version.add_argument("--dev24", action="store_true", help="Check the DEV-24 panel approval, surveys, DMA and WATCH")
	version.add_argument("--dev25", action="store_true", help="Check the heated 208-point survey and bed regulator")
	version.add_argument("--dev26", action="store_true", help="Check stationary nozzle control, fan and prior surveys")
	version.add_argument("--dev27", action="store_true", help="Check the feed gate, nozzle and prior surveys")
	version.add_argument("--dev28", action="store_true", help="Check direct nozzle heating, warm starts and the feed limit")
	version.add_argument("--dev29", action="store_true", help="Check both fixed feed lengths, warm starts and the 10 mm deadline")
	run(**vars(parser.parse_args()))
