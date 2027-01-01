# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Exercise DEV-28 ARM warm starts and the feed decision without hardware I/O."""
from struct import pack

from feed_control_test import ENABLE, PULSE, RECORD, WAIT, threshold
from hotend_control_test import COOL, DONE, HIGH, HOLD, Nozzle, STATE
from machine import require
from native_model import Algorithms


def start(arm):
	m = Nozzle(arm, direct=True)
	arm.set(STATE+264, pack("<I", 1))
	arm.set(RECORD, pack("<7I", 0, 0, 0, 0, 0, 1750, 0))
	return m


def inputs(arm):
	for tool, bed in ((49, 200), (2250, 200), (2150, 49), (2150, 700)):
		m = start(arm).tick(tool, bed, fault="NOZ LIMIT")
		require(not m.fired and not m.hold)
	for tool, bed in ((50, 50), (1980, 650), (2100, 699), (2101, 200), (2150, 200), (2249, 650)):
		m = start(arm)
		for _ in range(3):
			m.tick(tool, bed)
			require(not m.fired and not m.on and not m.pwm and m.stage == HIGH)
			require(arm.call("feed_check_next", RECORD, STATE, tool) == WAIT)
		if tool > 2100:
			m.tick(tool-19, bed)
			require(not m.target and not m.on)
			value = tool-20
			while value > 2150:
				m.tick(value, bed)
				require(not m.target and not m.on)
				value -= 10
			m.tick(value, bed)
		require(m.target == 2150 and not m.fired and not m.pwm)
	start(arm).tick(1980).tick(1980, fresh=False, fault="NOZ CLOCK")
	start(arm).tick(1980).tick(1980, us=126000, fault="NOZ CLOCK")
	start(arm).tick(1980, 650).tick(1980, 680, fault="BED RESPONSE")
	start(arm).tick(1980).tick(2021, fault="NOZ SENSOR CHANGE")
	Nozzle(arm, fan=True).tick(350, fault="NOZ BASELINE")
	print("PASS direct 215 C start, initial power off, residual bed heat, no early feed, sensor and clock stops",
		flush=True)


def frozen(arm):
	# A constant ADC value is possible even with fresh DMA transfers.
	# In the initial warm-start build, 214.5 C authorized all 367 steps.
	for tool in (200, 2100, 2101, 2145, 2150, 2180, 2249):
		m = start(arm)
		cooling = tool > 2100
		duration = 20000 if cooling else 10000
		for _ in range(duration//100-1):
			m.tick(tool)
			require(m.stage == HIGH and not m.hold)
			require(arm.call("feed_check_next", RECORD, STATE, tool) == WAIT)
			if cooling:
				require(not (m.on or m.pwm or m.target or m.fired))
		m.tick(tool, fault="NOZ COOLING" if cooling else "NOZ RESPONSE")
		require(m.ms == duration and not m.hold and bool(m.fired) != cooling)
	print("PASS frozen inputs at 20 to 224.9 C, no feed and no heat during passive cooling", flush=True)


def passive_start(arm):
	# A 224 C nozzle falling 0.4 C/s is still above target at 20 s.
	# Every sample up to and including the request must have zero duty.
	m = start(arm)
	for i in range(226):
		tool = 2240-round(i*0.4)
		m.tick(tool)
		require(not (m.on or m.pwm or m.fired or m.hold))
		require(arm.call("feed_check_next", RECORD, STATE, tool) == WAIT)
		if m.target:
			break
	require(m.ms > 20000 and m.tool == m.target == 2150)

	# A 2 C drop followed by a flat signal cannot authorize heat.
	m = start(arm)
	for i in range(399):
		m.tick(2240-min(i, 20))
		require(not (m.on or m.pwm or m.fired or m.target or m.hold))
	m.tick(2220, fault="NOZ COOLING")
	require(m.ms == 40000 and not m.fired and not m.hold)
	print("PASS slow passive start from 224 C and cooling stall above target, no early power", flush=True)


def cooling_start(arm):
	# A hot block can still cool at the sensor after heater power resumes.
	# At ten seconds this trace is 2.6 C below its starting temperature.
	for recovers in (True, False):
		m = start(arm)
		for i in range(1, 203):
			if i <= 50:
				tool = 1920-(i-1)
			elif i <= 100:
				tool = 1871+23*(i-50)//50
			else:
				tool = 1894+(i-100 if recovers else 0)
			m.tick(tool)
			require(not m.hold and arm.call("feed_check_next", RECORD, STATE, tool) == WAIT)
		require(m.fired and m.ms == 20200)
		if recovers:
			m.tick(tool+1)
			require(m.stage == HIGH and m.target == 2150)
		else:
			m.tick(tool, fault="NOZ SLOW")
			require(m.ms == 20300 and not m.hold)

	# Small variations on a warm sensor and a falling cold sensor must
	# still fail the short response check.
	for initial, drop in ((1920, 19), (320, 30)):
		m = start(arm)
		for i in range(99):
			m.tick(initial-min(i, drop))
		m.tick(initial-drop, fault="NOZ RESPONSE")
		require(not m.hold)
	print("PASS residual cooling, unchanged 20 s heater deadline and 10 s sensor check", flush=True)


def feed_start_band(arm):
	# Five seconds at the edge can be followed by a dip during a feed.
	for edge, accepted in ((2144, 2145), (2156, 2155)):
		m = start(arm)
		for _ in range(3):
			m.tick(1980)
		for value in range(1990, edge, 10):
			m.tick(value)
		for _ in range(60):
			m.tick(edge)
			require(not m.hold and arm.call("feed_check_next", RECORD, STATE, edge) == WAIT)
		require(m.stable and m.ms-m.stable >= 5000)
		m.tick(accepted)
		require(m.stage == HOLD and arm.call("feed_check_next", RECORD, STATE, accepted) == ENABLE)
	print("PASS no start at 214.4 or 215.6 C, start at 214.5 or 215.5 C after settling", flush=True)


def response(arm, initial, duty):
	# Synthetic thermal mass with a delayed thermistor. Each update uses
	# the actual binary request from the previous 4 ms controller tick.
	temp = sensor = initial
	m = start(arm)
	steps = 0
	enabled = False
	for _ in range(75001):
		temp += .004*(3.2*m.on - (3.2*duty/255/198)*(temp-17))
		sensor += .004*(temp-sensor)/1.1
		value = round(sensor*10)
		m.tick(value, 650, us=4000)
		require(m.target in (0, 2150) and m.stage in (HIGH, HOLD, COOL, DONE))
		if m.ms <= 300 or (not m.fired and initial > 210 and m.peak-m.tool < 20):
			require(not m.on and not m.pwm)
		if m.stage == DONE:
			break
		action = arm.call("feed_check_next", RECORD, STATE, value)
		require(action in (WAIT, ENABLE, PULSE), initial, duty, action, steps, m.ms)
		if action == ENABLE:
			require(not enabled and not steps and m.hold-m.stable >= 5000 and m.stage == HOLD)
			arm.set(RECORD+24, pack("<I", 1))
			enabled = True
		if action == PULSE:
			require(enabled and 2140 <= m.tool <= 2160 and value >= 1750)
			arm.call("feed_record", RECORD, STATE)
			steps += 1
			if steps == 367:
				arm.set(RECORD+24, pack("<I", 0))
				enabled = False
	require(m.stage == DONE and steps == 367 and not enabled and not m.on)
	require(m.fired and not m.blown and m.off-m.hold == 30000 and m.ms-m.off == 20000)
	print("PASS simulated start", initial, "C at nominal hold duty", duty,
		"of 255, 367 feed steps, hold at", m.hold, "ms, final cooling verified", flush=True)


def verify():
	arm = Algorithms("warm-start", "feed_control", "hotend_control", "temperature", revision=28)
	threshold(arm)
	inputs(arm)
	frozen(arm)
	passive_start(arm)
	cooling_start(arm)
	feed_start_band(arm)
	for initial, duty in ((210, 80), (210.1, 110), (215, 120), (220, 90)):
		response(arm, initial, duty)


if __name__ == "__main__":
	verify()
