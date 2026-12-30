# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Exercise active ADC boundaries using the linked DEV-13 ARM code."""
from struct import unpack

from diagnostic_devices import ADC
from firmware_f103 import TWO_PASS, images
from machine import Machine, SRAM, require
from usb_f103 import PREFIX, SLOTS, unpack_slot


def check_slot(name, slot):
	_, syms = unpack_slot((TWO_PASS/(name+".elf")).read_bytes(), name)
	m = Machine({SLOTS[name]: bytes(PREFIX)+slot}, {})
	stats = SRAM+0xd000
	require(syms["__bss_end"] < stats)

	def window(values, timeout=False):
		m.write(stats, bytes(16))
		m.feed(ADC, [2]*len(values)+([0]*2048 if timeout else []))
		m.feed(ADC+0x4c, values)
		answer, = m.run(syms["q5_cold_window"], [stats], list(range(13)), 1, 100000, 1)
		channels = [v for op, reg, _, v in m.events if op == "write" and reg == ADC+0x34]
		require(channels == ([11, 10]*16)[:len(values)+int(timeout)], channels)
		return (m.string(answer).decode() if answer else "", *unpack("<4I", m.cpu.mem_read(stats, 16)))

	# A single out-of-range conversion on either channel must stop
	# the check after the pair, before averaging any later values.
	for channel in range(2):
		for v in range(4096):
			first = [3940, 3940]
			first[channel] = v
			if v < 4 or v >= 4092:
				reason = "ADC RAIL"
			elif v < 3847:
				reason = "ADC HOT"
			elif v > 4012:
				reason = "ADC COLD"
			else:
				reason = ""
			actual = window(first+([] if reason else [3940]*30))
			require(actual[:2] == (reason, int(not reason)), name, channel, v, actual)
	for v in range(3847, 4013):
		# A uniform stream is rounded down to a multiple of four.
		# The unfiltered 12.0..32.0 band ends at 3973, whereas the
		# reduced temperature passes from 3848 through 3975.
		valid = 3848 <= v <= 3975
		answer = window([v, v]*16)
		require(answer == ("" if valid else "ADC WINDOW", int(valid), int(v > 3973), 0, 0), v, answer)
	require(window([3912, 3948]*16) == ("", 1, 0, 0, 50))
	require(window([3948, 3912]*16) == ("", 1, 0, 0, 50))
	require(window([3908, 3948]*16) == ("ADC DIFFERENCE", 0, 1, 0, 55))
	require(window([3948, 3908]*16) == ("ADC DIFFERENCE", 0, 1, 0, 55))
	# A rail flag is specific to one window. A timeout shuts down ADC1
	# and the following call must fail without reading stale values.
	require(window([3940]*31+[4092]) == ("ADC RAIL", 0, 0, 0, 0))
	require(window([3940]*32) == ("", 1, 0, 0, 0))
	require(window([3940]*31, timeout=True) == ("ADC TIMEOUT", 0, 0, 0, 0))
	require(m.events[-1] == ("write", ADC+8, 4, 0))
	require(window([]) == ("ADC FAULT", 0, 0, 0, 0) and not m.events)
	print("PASS", name, "4096 raw values per input, 166 uniform windows, difference, rail and timeout", flush=True)


def verify(slots):
	for name, slot in slots.items():
		check_slot(name, slot)


if __name__ == "__main__":
	verify(images(True, revision=13)[1])
