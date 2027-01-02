# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Exercise both supervised feed lengths on ARM with modeled sensor inputs."""
from struct import pack, unpack

from feed_control_test import ENABLE, PULSE, RECORD, TEMP, TIME, WAIT
from hotend_control_test import HIGH, HOLD, STATE
from machine import require
from native_model import Algorithms
from warm_start_test import start


def ready(arm, length):
	m = start(arm)
	arm.set(STATE+264, pack("<I", length))
	for _ in range(3):
		m.tick(1980)
	for tool in range(1990, 2140, 10):
		m.tick(tool)
	return m


def decision(arm, window=2150):
	return arm.call("feed_check_next", RECORD, STATE, window)


def dip(arm):
	# One-second samples around the first plateau on the cold and warm
	# DEV-28 runs. Interpolate between samples. These are input traces,
	# not predictions of nozzle behavior after a longer feed begins.
	for trace in (
		(2139, 2146, 2150, 2152, 2153, 2152, 2151, 2147, 2145, 2141, 2138,
			2136, 2133, 2132, 2130, 2130, 2130, 2130, 2131, 2133, 2135, 2138,
			2139, 2142, 2144, 2145, 2147, 2147, 2148, 2149, 2149, 2148, 2148, 2147, 2147, 2147),
		(2137, 2144, 2149, 2152, 2154, 2154, 2153, 2152, 2148, 2145, 2142,
			2138, 2135, 2132, 2131, 2130, 2129, 2129, 2130, 2130, 2132, 2133,
			2137, 2139, 2141, 2144, 2148, 2149, 2150, 2150, 2150, 2150, 2149, 2148, 2147, 2147),
	):
		m = ready(arm, 10)
		first_lock = fell = False
		# The original warm run stopped heating before 12 s of new
		# stability. Extend the last input by one simulated second.
		for a, b in zip(trace, (*trace[1:], trace[-1]), strict=True):
			for t in range(1, 11):
				value = a+round((b-a)*t/10)
				m.tick(value)
				if m.stable and m.ms-m.stable >= 5000:
					first_lock = True
				if first_lock and value < 2140:
					require(not m.stable)
					fell = True
				if m.hold:
					require(fell and m.hold-m.stable >= 12000 and decision(arm, value) == ENABLE)
					break
				require(m.stage == HIGH and decision(arm, value) == WAIT)
			if m.hold:
				break
		require(m.hold and fell, m.ms, m.tool)
	print("PASS two DEV-28 plateau traces, no motor enable before the dip and 12 s of new stability", flush=True)


def enable(arm, mm):
	m = ready(arm, mm)
	delay = 5000 if mm == 1 else 12000
	for _ in range(3+delay//100):
		require(decision(arm) == WAIT)
		m.tick(2150)
	require(m.stage == HOLD and m.hold == m.ms == m.stable+delay)
	require(decision(arm) == ENABLE and decision(arm, 1749) == TEMP)
	arm.set(RECORD+24, pack("<I", 1))
	require(decision(arm) == WAIT)
	return m


def late_dip(arm):
	# A later dip must block the next step as soon as the control
	# average leaves the band. The 16-pair inputs still clear 175 C.
	m = enable(arm, 10)
	for i in range(660):
		window = 2150 if i < 600 else 2139
		m.tick(window, us=4310)
		if m.tool < 2140:
			require(i >= 600 and m.tool == 2139 and decision(arm, window) == TEMP)
			require(unpack("<I", arm.memory(RECORD, 4))[0] == i)
			print("PASS late 213.9 C control average stopped pulse requests after", i, flush=True)
			return
		require(decision(arm, window) == PULSE)
		arm.call("feed_record", RECORD, STATE)
	raise AssertionError("Feed continued through two cold control periods")


def schedule(arm, mm):
	m = enable(arm, mm)
	deadline, count = (2000, 367) if mm == 1 else (20000, 3670)
	for i in range(count):
		m.tick(2150, us=4310)
		require(decision(arm) == PULSE, i, m.ms)
		if i == count-1:
			# Check the last edge again with a bad window, stale control
			# average, wrong target, invalid length or expired deadline.
			require(decision(arm, 1749) == TEMP)
			for offset, value, result in ((12, m.ms-126, TEMP), (24, 2149, TEMP),
					(264, 2, TEMP), (216, m.ms-deadline, PULSE), (216, m.ms-deadline-1, TIME)):
				old = arm.memory(STATE+offset, 4)
				arm.set(STATE+offset, pack("<I", value))
				require(decision(arm) == result, mm, offset, value)
				arm.set(STATE+offset, old)
		arm.call("feed_record", RECORD, STATE)
		require(decision(arm) == (TIME if i+1 == count else WAIT))
	require(unpack("<5I", arm.memory(RECORD, 20)) == (count, m.hold+4, m.hold+count*4310//1000, 2150, 2150))
	arm.set(RECORD+24, pack("<I", 0))
	for _ in range(30):
		m.tick(2150, us=4310)
		require(decision(arm) == WAIT)
	print("PASS", mm, "mm,", count, "scheduled pulses, final edge limits, no extra enable", flush=True)


def verify():
	arm = Algorithms("long-feed", "feed_control", "hotend_control", "temperature", revision=29)
	dip(arm)
	late_dip(arm)
	for mm in (1, 10):
		schedule(arm, mm)


if __name__ == "__main__":
	verify()
