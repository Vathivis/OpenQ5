# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Exercise the actual ARM regulator on synthetic data. No pin or serial access."""
from struct import unpack

from machine import SRAM, require
from native_model import Algorithms


STATE = SRAM+0x2000
WARM, MOVING, COMPLETE, FAULT = range(1, 5)


class Bed:
	def __init__(self, arm, check=False, *, t=166, b=147, fault=None):
		self.arm = arm
		self.ticks = 901
		arm.set(STATE, bytes([0xab])*300)
		self.read(arm.call("bed_begin", STATE, self.ticks, t, b, int(check)), fault)
		require(not self.on and not self.ms)

	def read(self, err, fault):
		message = self.arm.memory(err, 40).split(b"\0")[0].decode("ascii") if err else None
		# Linked Q5Thermal has a 40-byte prefix and two 60-byte regulators.
		words = unpack("<34I", self.arm.memory(STATE+160, 136))
		self.stage, _, self.on, _, _, self.ms, self.fired, _, self.stable, self.start = words[:10]
		self.count, self.total, self.gap = words[13:16]
		self.cold_tool, self.cold_bed, self.tool, self.bed, self.peak, self.low, self.high = words[16:23]
		target, requested, duty, power = unpack("<4I", self.arm.memory(STATE+24, 16))
		require(not target and not duty, "Heated the tool")
		require(message == fault, self.ms, message, fault, self.stage, self.bed, self.on)
		if fault:
			require(self.stage == FAULT and not (self.on or power or requested), "Live duty after a fault")
		else:
			require(self.stage in (WARM, MOVING, COMPLETE) and power == 255*self.on)
		return self

	def tick(self, b, *, t=166, us=100000, fault=None):
		self.ticks = (self.ticks-9*us) & 0xffffff
		return self.read(self.arm.call("bed_update", STATE, self.ticks, t, b), fault)

	def active(self):
		for _ in range(3):
			require(not self.tick(147).on, "Warmup before sample lock")
		require(self.tick(147).on and self.ms == 400)
		return self


def response(arm):
	for check, t, b in ((1, 166, 261), (0, 100, 147), (0, 166, 321)):
		Bed(arm, check, t=t, b=b, fault="BED START")
	m = Bed(arm, True)
	for i in range(1, 5001):
		m.tick(147+min(50, i//50), us=4000)
		require(m.on == (400 <= m.ms < 10000), m.ms, m.on)
	require(m.stage == COMPLETE and m.fired == 9600 and m.bed == 197 and m.gap == 100)
	m.tick(197, fault="BED STATE")
	for check in (False, True):
		m = Bed(arm, check).active()
		for _ in range(195):
			m.tick(147)
		m.tick(147, fault="BED RESPONSE")
		require(m.ms == 20000)
	print("PASS 10 s cap, 20 s observation, fixed targets, off-channel duty and response failures", flush=True)


def bad_sensors(arm):
	for t, b in ((49, 147), (420, 147), (166, 49), (166, 700)):
		Bed(arm).active().tick(b, t=t, us=1000, fault="BED LIMIT")
	Bed(arm, True).active().tick(350, us=1000, fault="BED LIMIT")
	Bed(arm).tick(198, fault="BED BASELINE")
	Bed(arm).active().tick(188, fault="BED SENSOR CHANGE")
	Bed(arm).active().tick(147, t=196, fault="TOOL RESPONSE")
	m = Bed(arm).active().tick(147, us=125000)
	require(m.on and m.gap == 125)
	m.tick(147, us=126000, fault="BED CLOCK")
	m.tick(147, fault="BED STATE")
	m = Bed(arm).active()
	for i in range(600):
		m.tick(170)
	m.tick(170, fault="BED SLOW")
	print("PASS short/open-range values, jumps, wrong channel, stale data and stalled bed", flush=True)


def soak(arm):
	# A deliberately simple plant. It tests control logic, not the Q5 thermal time constant.
	m = Bed(arm)
	temp = 14.7
	for i in range(6000):
		temp += .1*(.52*m.on-.003*(temp-14.7))
		m.tick(round(temp*10))
		if m.stage == MOVING:
			break
		require(not m.start and m.stage == WARM)
	require(m.stage == MOVING and m.start-m.stable >= 180000 and 640 <= m.bed <= 660)
	require(m.count == 1 and m.peak < 670)
	saved = m.arm.memory(STATE, 260)
	for i in range(8400):
		temp += .1*(.52*m.on-.003*(temp-14.7))
		m.tick(round(temp*10), t=166+min(62, i//25))
	require(m.ms-m.start == 840000 and m.count == 8401 and m.gap == 100)
	require(630 <= m.low <= m.total/m.count <= m.high <= 670)
	print("PASS simulated 180 s soak and 840 s hold", m.low/10, m.total/m.count/10, m.high/10, flush=True)
	for b in (629, 671):
		m.arm.set(STATE, saved)
		m.ticks = unpack("<I", saved[172:176])[0]
		m.tick(b, fault="BED BAND")
	m.arm.set(STATE, saved)
	m.ticks = unpack("<I", saved[172:176])[0]
	# The saved state may already be in the middle of an on cycle.
	require(not m.tick(655).on and m.tick(644).on)
	for _ in range(299):
		m.tick(644)
	m.tick(644, fault="BED ON TIME")
	print("PASS high and low survey stops and continuous demand with a frozen bed reading", flush=True)


def verify():
	arm = Algorithms("bed-regulator", "bed_control", "temperature", revision=25)
	response(arm)
	bad_sensors(arm)
	soak(arm)


if __name__ == "__main__":
	verify()
