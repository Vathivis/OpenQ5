# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Exercise the DEV-26 ARM controller. Inputs are synthetic, outputs are requests."""
from struct import unpack_from

from machine import SRAM, require
from native_model import Algorithms


STATE = SRAM+0x2000
FAN, LOW, HIGH, HOLD, COOL, DONE, FAULT = range(1, 8)


class Nozzle:
	def __init__(self, arm, fan=False, *, direct=False):
		self.arm = arm
		self.counter = 901
		arm.set(STATE, bytes([0xab])*300)
		arm.call("hotend_start", STATE, int(fan), self.counter)
		self.read()
		require(self.stage == (FAN if fan else HIGH if direct else LOW) and not (self.on or self.fan or self.ms))

	def read(self):
		# Q5Thermal has a 40-byte prefix and two 60-byte regulators.
		data = self.arm.memory(STATE, 264)
		self.target, bed_target, self.pwm, bed_pwm = unpack_from("<4I", data, 24)
		require(not bed_target and not bed_pwm, "Bed power requested")
		self.stage, self.error, ticks, _, self.ms, self.gap = unpack_from("<6I", data, 160)
		require(self.counter == ticks or self.stage == FAULT)
		self.on, self.fan, self.fired, self.blown, self.stable, self.hold, self.off, self.count, self.total = unpack_from("<9I", data, 196)
		self.base, _, self.tool, self.bed, self.peak, self.low, self.high, self.cut = unpack_from("<8i", data, 232)
		require(not (self.on and self.fan) and self.target in (0, 600, 2150))
		require(self.pwm <= {LOW: 128, HIGH: 192, HOLD: 192}.get(self.stage, 0))
		if self.stage in (COOL, DONE, FAULT):
			require(not (self.on or self.fan or self.pwm or self.target), "Live request after shutdown")
		if self.stage == FAN:
			require(not self.target and not self.on and not self.fired)
		else:
			require(not self.fan)

	def tick(self, tool=170, bed=150, *, us=100000, fresh=True, fault=None):
		self.counter = (self.counter-us*9) & 0xffffff
		result = self.arm.call("hotend_tick", STATE, self.counter, int(fresh), tool, bed)
		self.read()
		message = self.arm.memory(self.error, 32).split(b"\0")[0].decode("ascii") if self.error else None
		require(message == fault, self.ms, self.stage, self.tool, message, fault)
		require((self.stage == FAULT) == bool(fault) and result == (0 if fault else 2 if self.stage == DONE else 1))
		return self

	def active(self, us=100000):
		for _ in range(3):
			require(not self.tick().on, "Heat before qualification")
		require(self.target == 600 and self.tick(us=us).on and self.pwm == 128)
		return self

	def approach(self):
		self.active()
		for value in range(180, 590, 10):
			self.tick(value)
		for _ in range(53):
			self.tick(600)
		require(self.stage == HIGH and self.target == 2150 and not self.pwm and not self.stable)
		return self

	def at_target(self):
		self.approach()
		for value in range(610, 2140, 10):
			self.tick(value)
		for _ in range(3):
			self.tick(2150)
		require(self.stage == HIGH and self.stable and not self.hold)
		return self


def power(arm):
	m = Nozzle(arm, fan=True)
	for i in range(1, 2001):
		m.tick(170, 260, us=4000)
		require(m.fan == (i < 2000))
	require(m.stage == DONE and m.ms == 8000 and m.blown == 7996)
	m.tick(fault="NOZ STATE")
	Nozzle(arm, fan=True).tick(170).tick(200, fault="FAN HEAT")
	# The two cold channels qualify independently, also with a 9 C difference.
	require(Nozzle(arm).tick(170, 260).base == 170)
	for tool, bed in ((119, 170), (321, 170), (170, 119), (170, 321)):
		Nozzle(arm).tick(tool, bed, fault="NOZ BASELINE")
	# A shorter final acquisition must not add another 4 ms of power.
	for maximum, windows in ((128, 12), (192, 18)):
		m = Nozzle(arm).active(us=100100) if maximum == 128 else Nozzle(arm).approach().tick(600, us=100100)
		require(m.pwm == maximum and m.on)
		for i in range(1, windows+1):
			m.tick(m.tool, us=4000 if i < windows else 3740)
			require(m.on == (i < windows), i, m.ms, m.on)
		require(m.fired > 0 and not m.on)
	print("PASS cold fan, independent baselines, qualification, clock wrap and both PWM cutoffs", flush=True)


def failures(arm):
	for t, b in ((49, 150), (700, 150), (170, 49), (170, 400)):
		Nozzle(arm).active().tick(t, b, us=4000, fault="NOZ LIMIT")
	Nozzle(arm).approach().tick(2250, us=4000, fault="NOZ LIMIT")
	Nozzle(arm).active().tick(211, fault="NOZ SENSOR CHANGE")
	Nozzle(arm).active().tick(170, 180, fault="BED RESPONSE")
	Nozzle(arm).active().tick(fresh=False, fault="NOZ CLOCK")
	m = Nozzle(arm).active().tick(us=125000)
	require(m.gap == 125)
	m.tick(us=126000, fault="NOZ CLOCK").tick(fault="NOZ STATE")
	m = Nozzle(arm).active()
	while m.ms < 9900:
		m.tick()
	m.tick(fault="NOZ RESPONSE")
	m = Nozzle(arm).active().tick(195)
	while m.ms < 20400:
		m.tick(195)
	m.tick(195, fault="NOZ SLOW")
	m = Nozzle(arm).at_target()
	m.tick(2115).tick(2080)
	for _ in range(49):
		m.tick(2080)
	m.tick(2080, fault="NOZ LOST")
	m = Nozzle(arm).at_target()
	while m.ms < 300000:
		m.tick(2130)
	m.tick(2130, us=1000, fault="NOZ TIME")
	print("PASS stale data, cold and hot limits, wrong channel, absent, stalled and lost heating, total time", flush=True)


def settle(arm):
	m = Nozzle(arm).at_target()
	# The first crossing is not an accepted hold. A brief overshoot
	# restarts settling, without changing the existing high or loss trips.
	m.tick(2180).tick(2205)
	require(not m.stable and m.stage == HIGH)
	m.tick(2180)
	for _ in range(53):
		m.tick(2150)
	require(m.stage == HOLD and m.hold-m.stable == 5000 and m.count == 1 and m.peak == 2205)
	m.tick(2180).tick(2201, fault="NOZ BAND")
	m = Nozzle(arm).at_target()
	for _ in range(350):
		m.tick(2150)
	require(m.stage == COOL and m.off-m.hold == 30000 and m.count == 301)
	require(m.low == m.high == m.cut == 2150 and m.total == 2150*301)
	m.tick(2125)
	for _ in range(198):
		m.tick(2101)
	m.tick(2101, fault="NOZ COOLING")
	print("PASS settling after overshoot, hold rejection, inclusive statistics and failed cooling", flush=True)


def plant(arm):
	# Illustrative thermal mass from native_temperature_test. Heat follows
	# the actual binary PWM request, with a separate delayed thermistor.
	m = Nozzle(arm)
	temp = sensor = 17.
	stages = set()
	for _ in range(75001):
		temp += .004*(3.2*m.on-.008*(temp-17.))
		sensor += .004*(temp-sensor)/1.1
		m.tick(round(sensor*10), us=4000)
		stages.add(m.stage)
		if m.stage == DONE:
			break
	require(stages == {LOW, HIGH, HOLD, COOL, DONE})
	require(m.gap == 100 and m.off-m.hold == 30000 and m.ms-m.off == 20000)
	require(2100 <= m.low <= m.total/m.count <= m.high <= 2200 and m.cut-m.tool >= 50)
	require(m.fired and not m.blown)
	print("PASS 4 ms synthetic nozzle response, elapsed ms, hold min/mean/max C, final C",
		m.ms, m.low/10, round(m.total/m.count/10, 2), m.high/10, m.tool/10, flush=True)


def verify():
	arm = Algorithms("nozzle-regulator", "hotend_control", "temperature", revision=26)
	power(arm)
	failures(arm)
	settle(arm)
	plant(arm)


if __name__ == "__main__":
	verify()
