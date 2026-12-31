# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Run the DEV-17 probe and PC checks without emulating board peripherals."""
from time import monotonic

import grid_client_test
import native_repeat_grid_test
import probe_client_test
import repeat_client_test
import repeat_probe_test


def run():
	start = monotonic()
	repeat_probe_test.run()
	native_repeat_grid_test.run()
	probe_client_test.faults("dev-17")
	grid_client_test.verify()
	repeat_client_test.verify()
	print(f"PASS probe checks in {monotonic()-start:.1f} s. No board peripherals, USB update or hardware test.")


if __name__ == "__main__":
	run()
