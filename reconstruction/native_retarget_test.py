# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Retarget the DEV-14 heater model with controlled paired samples. No board I/O."""
from machine import require
from native_executor_test import Runtime, UNITS, POSITION, TEMPERATURE
from native_model import Algorithms
from native_temperature_test import Model, controls, faults, simulated_plant, HIGH, LOST, OFF_RISE, SLOW
from native_travel_test import COLD


def seeded(m, channel, *, hold=True):
	m.start(seed=False, now=0xfffff000)
	for _ in range(3):
		m.sample(600, 600)
	if hold:
		m.target(channel, 600)
		for _ in range(3):
			m.sample(600, 600)
		require(m.ready(channel))


def sample(m, i, value, reason=0):
	pair = [600, 600]
	pair[i] = value
	return m.sample(*pair, expect=reason, channel=i)[i]


def passive(m, i):
	for last in (0, 420, 800):
		seeded(m, i, hold=False)
		m.target(i, 400)
		m.target(1-i, 800)
		for j in range(1, 100):
			if j == 40:
				m.target(i, 410)
			if j == 80:
				m.target(i, 0)
			require(not sample(m, i, 600+j))
		m.target(i, last)
		require(not m.ready(i) and not m.read()[8+i])
		sample(m, i, 700, OFF_RISE)
	# Exact cold-start jumps previously used to inject active faults.
	# There was no commanded duty during the first sample interval.
	m.start()
	m.target(i, 600)
	m.sample(210 if i else 600, 700 if i else 200, expect=OFF_RISE, channel=i)


def drift(m, i):
	# A held reading outside +/-5 C must trip after five seconds, even
	# with a small increase or transient requests before recovery.
	for value, changes in ((540, (601,)), (660, (601,)), (540, (540, 600)),
			(540, (0, 600)), (540, (400, 600)), (540, (540,))):
		seeded(m, i)
		for _ in range(49):
			sample(m, i, value)
		for target in changes:
			m.target(i, target)
			require(not m.ready(i) and not m.read()[8+i])
		sample(m, i, value)
		if changes == (540,):
			m.target(i, 600)
		sample(m, i, value, LOST)
	# The previous reading fits the new band, but the next reading
	# is still 5.1 C high. At exactly 5.0 C, the timer must clear.
	for value in (692, 691):
		seeded(m, i)
		for _ in range(49):
			sample(m, i, 651)
		m.target(i, 641)
		require(not sample(m, i, value))
		sample(m, i, 692, LOST if value == 692 else 0)
	# An increased request is not a transition to passive cooling.
	seeded(m, i)
	sample(m, i, 630)
	m.target(i, 601)
	sample(m, i, 701, HIGH)
	# A genuinely lower request can cool, then settle for three readings.
	seeded(m, i)
	sample(m, i, 660)
	m.target(i, 500)
	for _ in range(60):
		require(not sample(m, i, 660) and not m.ready(i))
	for k in range(3):
		sample(m, i, 500)
		require(bool(m.ready(i)) == (k == 2))
	# Three readings at a new target can also resolve a low excursion.
	seeded(m, i)
	for _ in range(49):
		sample(m, i, 540)
	m.target(i, 540)
	for k in range(3):
		sample(m, i, 540)
		require(bool(m.ready(i)) == (k == 2))
	m.target(i, 600)
	for _ in range(60):
		sample(m, i, 540)
	require(not m.ready(i))


def rise(m, i):
	wait = 600 if i else 200
	seeded(m, i, hold=False)
	m.target(i, 800)
	for k in range(1, wait):
		if k%40 == 0:
			m.target(i, 600)
			m.target(i, 800)
		sample(m, i, 600)
	sample(m, i, 600, SLOW)
	# A new demand exactly 5 C above the measured value starts a
	# normal warmup. No false ready report is allowed on a flat trace.
	seeded(m, i)
	for _ in range(49):
		sample(m, i, 549)
	m.target(i, 599)
	for _ in range(wait-1):
		sample(m, i, 549)
		require(not m.ready(i))
	sample(m, i, 549, SLOW)


def executor():
	a = Algorithms("retarget-executor", *UNITS, revision=14)
	for option in ("S", "R"):
		r = Runtime(a)
		r.line("G28")
		r.line("M109 S215")
		r.line("M109 "+option+"200")
		if option == "S":
			require(not r.submit("G1 X1 E0.1"))
			r.stopped(POSITION)
			require(r.state()[2] == COLD and not r.steps[3])
		else:
			r.line("G1 X1 E0.1")
			require(r.steps[3] == 36)
	r = Runtime(a)
	r.line("G28")
	r.line("M109 S200")
	require(r.submit("G1 E30 F300"))
	require(not r.call("sample", r.now+100, 1989, 200, 0))
	r.stopped(TEMPERATURE)
	require(r.state()[2] == 0 and not r.steps[3])
	print("PASS S skips cooling, R waits, cold extrusion and readiness loss stop without an E step")


def run():
	m = Model(Algorithms("retarget", "temperature", revision=14))
	faults(m, wait_for_duty=True)
	controls(m)
	simulated_plant(m)
	for i in (0, 1):
		passive(m, i)
		drift(m, i)
		rise(m, i)
	print("PASS DEV-14 thermal supervision,", m.cases, "starts and", m.samples, "sensor pairs")
	executor()


if __name__ == "__main__":
	run()
