# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Exercise DEV-27 feed decisions on ARM. No GPIO or physical I/O."""
from math import pi, sin
from struct import pack, unpack

from hotend_control_test import HOLD, Nozzle, STATE
from machine import SRAM, require
from native_model import Algorithms
from native_temperature_test import HEAT, Model

RECORD = SRAM+0x3800
WAIT, ENABLE, PULSE, TEMP, TIME = range(5)


def threshold(arm):
	for target, measured, allowed in ((1700, 1700, False), (1749, 1750, False), (1750, 1749, False),
			(1750, 1750, True), (1750, 1751, True), (1760, 1750, True), (2150, 2150, True)):
		m = Model(arm)
		m.start()
		m.target(0, target)
		# The first pair after a new command covers the prior off interval.
		m.sample(210, 200)
		for _ in range(3):
			m.sample(measured, 200)
		require(m.ready(0), target, measured)
		require(arm.call("extrusion_ready", HEAT, m.now+125) == allowed, target, measured)
		require(not arm.call("extrusion_ready", HEAT, m.now+126))
		m.target(0, 0)
		require(not arm.call("extrusion_ready", HEAT, m.now))
	print("PASS ARM minimum checks target and measured temperature independently at 174.9/175.0 C", flush=True)


def feed_nozzle(arm):
	m = Nozzle(arm)
	arm.set(STATE+264, pack("<I", 1))  # DEV-27 appends the feed-selection flag.
	# at_target() operates on the same controller instance.
	return m.at_target()


def crossing(arm):
	for amplitude, expected in ((20, 0), (5, 367)):
		m = feed_nozzle(arm)
		arm.set(RECORD, pack("<7I", 0, 0, 0, 0, 0, 1750, 0))
		steps = 0
		# A brief crossing of the ready band used to allow a partial
		# feed. Replay an eight-second cycle with 4 ms DMA intervals.
		for tick in range(1, 4001):
			tool = 2150+round(amplitude*sin(2*pi*tick/2000))
			m.tick(tool, us=4000)
			action = arm.call("feed_check_next", RECORD, STATE, tool)
			require(action in (WAIT, ENABLE, PULSE))
			if action == ENABLE:
				require(expected and m.hold-m.stable >= 5000 and not steps)
				arm.set(RECORD+24, pack("<I", 1))
			if action == PULSE:
				arm.call("feed_record", RECORD, STATE)
				steps += 1
				if steps == 367:
					break
		require(steps == expected and bool(m.hold) == bool(expected))
	print("PASS 8 s cycle about 215 C, no feed at +/-2 C, all 367 edges requested at +/-0.5 C", flush=True)


def schedule(arm):
	def expect(action, window=2150):
		actual = arm.call("feed_check_next", RECORD, STATE, window)
		require(actual == action, "Expected feed action", action, actual, window, m.ms)

	def configure(minimum, enabled):
		arm.set(RECORD+20, pack("<2I", minimum, enabled))

	arm.set(RECORD, bytes(28))
	configure(1750, 0)
	m = feed_nozzle(arm)
	expect(WAIT)
	for _ in range(50):
		m.tick(2150)
	require(m.stage == HOLD and m.hold == m.ms)
	expect(TEMP, 1749)
	expect(ENABLE, 1750)
	configure(1770, 0)
	expect(TEMP, 1769)
	expect(ENABLE, 1770)
	configure(1750, 1)
	expect(WAIT)
	m.tick(2150, us=3000)
	expect(WAIT)
	m.tick(2150, us=1000)
	expect(PULSE)
	# A fresh cold DMA window, a stale average, and a lost regulator lock
	# must each block the next edge, independent of the other channels.
	expect(TEMP, 1749)
	checkpoint = arm.memory(STATE, 268)
	arm.set(STATE+12, pack("<I", m.ms-126))
	expect(TEMP)
	arm.set(STATE, checkpoint)
	arm.set(STATE+24, pack("<I", 2149))
	expect(TEMP)
	arm.set(STATE, checkpoint)
	arm.set(STATE+216, pack("<I", m.ms-2001))
	expect(TIME)
	arm.set(STATE, checkpoint)
	for step in range(367):
		if step:
			m.tick(2150, us=4000)
		expect(PULSE)
		arm.call("feed_record", RECORD, STATE)
		if step < 366:
			expect(WAIT)
	require(unpack("<5I", arm.memory(RECORD, 20)) == (367, m.hold+4, m.hold+1468, 2150, 2150))
	expect(TIME)
	configure(1750, 0)
	m.tick(2150, us=4000)
	expect(WAIT)
	arm.set(RECORD, bytes(20))
	configure(1750, 1)
	for _ in range(7):
		m.tick(2110, us=4000)
	expect(TEMP)
	print("PASS 367 timed feed requests, warmup, stale, below minimum, changed target, lost lock and timeout", flush=True)


def verify():
	arm = Algorithms("feed-controller", "feed_control", "hotend_control", "temperature", revision=27)
	threshold(arm)
	schedule(arm)
	crossing(arm)


if __name__ == "__main__":
	verify()
