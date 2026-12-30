# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Exercise the settings reported by HEATCFG? with no printer connected."""
from struct import pack_into, unpack

from firmware_settings_test import image
from machine import SRAM, require
from native_executor_test import RUN, UNITS, Runtime
from native_model import Algorithms
from native_temperature_test import BED

RECORD = SRAM+0x4400
OUTPUT = SRAM+0x5000
SAVED_TOOL = (1, 255, 24000, 880, 80000)


def profile(e):
	# A synthetic record containing only the numeric fields reported by
	# DEV-04. This is not a copy of the printer's EEPROM.
	for address, values in ((216, SAVED_TOOL), (106, BED)):
		e[address], e[address+14] = values[:2]
		pack_into("<3f", e, address+2, *(v/1000 for v in values[2:]))
	e[104] = 0
	e[104] = sum(e[:1100]) & 255
	return e


def run():
	arm = Algorithms("saved_heat", *UNITS, "heat_profile")
	arm.set(RECORD, bytes(profile(image())))
	require(arm.call("heat_settings", RECORD, OUTPUT))
	gain = unpack("<10i", arm.memory(OUTPUT, 40))
	require(gain == SAVED_TOOL+BED)
	for target in range(170, 241, 10):
		r = Runtime(arm, now=0xfffe2000, gains=gain)
		r.line(f"M104 S{target}")
		r.line("M140 S60")
		first, lost, lo, hi = 0, 0, 3000, 0
		for i in range(1, 3601):
			require(r.advance(100000))
			heat = r.heat()
			require(not heat[0] and heat[6:8] == (target*10, 600))
			ready = arm.call("extrusion_ready", RUN+100, r.now)
			if ready:
				require(heat[4] >= 1700)
				if not first:
					first = i
			if first:
				lost += int(not ready)
				lo, hi = min(lo, heat[4]), max(hi, heat[4])
		require(first and hi <= 10*target+10 and lo >= 10*target-10, target, first, lo, hi)
		if target == 170:
			require(lost and lo < 1700, "Threshold did not block the cold sample")
		else:
			require(not lost, target, lost)
		if target == 200:
			require((first, lo, hi) == (883, 1990, 2001))
		r.line("M104 S0")
		r.line("M140 S0")
		require(r.heat()[6:] == (0, 0, 0, 0))
		print(f"Saved profile model {target} C, ready {first/10} s, range {lo/10}..{hi/10} C, blocked {lost/10} s")
	print("PASS saved Q5 gains, eight paired holds, 28800 sensor pairs, no output driver")


if __name__ == "__main__":
	run()
