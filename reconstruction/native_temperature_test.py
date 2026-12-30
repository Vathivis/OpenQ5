# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Offline thermistor traces and closed-loop tests. No physical heaters."""
from struct import pack, pack_into, unpack

from machine import SRAM, require
from native_model import Algorithms

HEAT, GAIN = SRAM+0x2000, SRAM+0x3000
# Synthetic test input. The first PID example uses the Q5 Klipper file.
# The bed uses the reconstructed type 0 (on/off) default.
TOOL = (1, 255, 14529, 557, 94802)
BED = (0, 255, 196000, 33020, 290000)
PROFILE, INPUT, LIMIT, CLOCK, SLOW, LOST, HIGH, OFF_RISE, STOP = range(1, 10)


class Model:
	def __init__(self, arm):
		self.arm = arm
		self.samples = self.cases = 0

	def start(self, tool=TOOL, bed=BED, now=0, ok=True, seed=True):
		self.cases += 1
		self.now = now
		self.arm.set(GAIN, pack("<10i", *tool, *bed))
		self.arm.set(HEAT, b"\xe7"*192)
		require(self.call("init", GAIN, self.now) == ok)
		if ok:
			require(self.read()[4:] == (0,)*6)
			if seed:
				for _ in range(3):
					self.sample(210, 200)
		else:
			self.fault(PROFILE)

	def call(self, name, *args):
		return self.arm.call("heat_"+name, HEAT, *args)

	def read(self):
		return unpack("<4I4i2I", self.arm.memory(HEAT, 40))

	def fault(self, reason, channel=None):
		flag, source, *rest = self.read()
		require(flag == reason and (channel is None or channel == source), reason, self.read())
		require(rest[-4:] == [0]*4, "power after fault")
		require(not self.call("set", 0, 2000, self.now))
		require(not self.call("sample", self.now+100, 210, 200, 0))
		require(not self.call("guard", self.now+100, 0))
		require(self.read() == (flag, source, *rest))
		require(not self.arm.call("extrusion_ready", HEAT, self.now))

	def target(self, i, value, ok=True):
		require(self.call("set", i, value, self.now) == ok, i, value, self.read())

	def sample(self, tool, bed, bad=0, dt=100, expect=0, channel=None):
		self.samples += 1
		self.now = (self.now+dt) & 0xffffffff
		rc = self.call("sample", self.now, tool, bed, bad)
		if expect:
			require(not rc, self.now, self.read(), expect)
			self.fault(expect, channel)
		else:
			require(rc, self.now, tool, bed, self.read())
		return self.read()[-2:]

	def ready(self, i):
		return self.call("ready", i, self.now)

	def warm(self):
		self.start()
		self.target(0, 2000)
		self.target(1, 600)
		require(self.sample(210, 200) == (255, 255))


def profiles(arm):
	# A private version 16 fixture. Fields not used by the controller
	# contain a pattern to distinguish neighbouring record offsets.
	e = bytearray(b"\x73"*1100)
	e[0], e[105] = 1, 16
	for addr, record in ((216, TOOL), (106, BED)):
		e[addr], e[addr+14] = record[:2]
		pack_into("<fff", e, addr+2, *[x/1000 for x in record[2:]])

	def read(data, good=False, update=True):
		if update:
			data[104] = 0
			data[104] = sum(data) & 255
		arm.set(HEAT, bytes(data))
		arm.set(GAIN, b"\xe7"*40)
		require(arm.call("heat_settings", HEAT, GAIN) == good)
		g = unpack("<10i", arm.memory(GAIN, 40))
		if good:
			require(g == (*TOOL, *BED), g)
		else:
			require(g[1] == g[6] == 0, "Invalid profile published")

	read(e, True)
	for addr in (0, 105, 216, 106, 230, 120):
		bad = bytearray(e)
		bad[addr] = 0 if addr in (0, 230, 120) else 3
		read(bad)
	for addr in (108, 112, 116, 218, 222, 226):
		for n in (float("inf"), float("nan"), -1., 700.):
			bad = bytearray(e)
			pack_into("<f", bad, addr, n)
			read(bad)
	e[1099] ^= 1
	read(e, update=False)
	print("PASS temperature settings, one decoded profile and 31 rejections")


def faults(m, *, wait_for_duty=False):
	for i, value in ((0, 2), (1, 0), (1, 256), (2, 0), (2, -1), (2, 500001),
			(3, -1), (3, 100001), (4, -1), (4, 600001)):
		g = list(TOOL)
		g[i] = value
		m.start(tool=g, ok=False)
	m.start(bed=(2, *BED[1:]), ok=False)
	m.start(seed=False)
	m.target(1, 400, False)
	m.fault(LIMIT)
	for bad, source in ((1, 0), (2, 1), (3, 2), (0x80, 2)):
		m.warm()
		m.sample(210, 200, bad, expect=INPUT, channel=source)
	for t, b, i in ((49, 200, 0), (2500, 200, 0), (210, 49, 1), (210, 1100, 1),
			(2147483647, 200, 0), (210, -2147483648, 1)):
		m.warm()
		m.sample(t, b, expect=LIMIT, channel=i)
	for i, v in ((2, 500), (0, 299), (1, -1), (0, 2401), (1, 1001)):
		m.warm()
		m.target(i, v, False)
		m.fault(LIMIT)
	for dt in (0, 74, 126, 0xffffffff):
		m.warm()
		m.sample(210, 200, dt=dt, expect=CLOCK)
	for trip, delay, reason in ((1, 1, STOP), (0, 126, CLOCK)):
		m.warm()
		require(m.call("guard", m.now+125, 0))
		require(not m.call("guard", m.now+delay, trip))
		m.fault(reason)
	for i, wait in ((0, 200), (1, 600)):
		m.start(now=0xfffff000)
		m.target(i, 600)
		for n in range(1, wait):
			m.sample(211, 201)
			if n%5 == 0:
				m.target(i, 601+n%2)
		m.sample(211, 201, expect=SLOW, channel=i)
	m.start()
	m.target(0, 600)
	# DEV-14 monitors the final passive interval. Establish active
	# duty before injecting a jump intended for the active regulator.
	if wait_for_duty:
		require(m.sample(210, 200)[0])
	for _ in range(3):
		m.sample(600, 200)
	require(m.ready(0))
	for _ in range(50):
		m.sample(540, 200)
	m.sample(540, 200, expect=LOST, channel=0)
	m.start()
	m.target(1, 600)
	if wait_for_duty:
		require(m.sample(210, 200)[1])
	m.sample(210, 700, expect=HIGH, channel=1)
	m.warm()
	m.target(0, 0)
	require(m.read()[-2:] == (0, 255))
	m.sample(310, 202, expect=OFF_RISE, channel=0)
	m.start()
	m.sample(206, 300, expect=OFF_RISE, channel=1)


def controls(m):
	m.start(now=0xffffff00)
	m.target(0, 2000)
	m.target(1, 600)
	require(m.sample(220, 210, dt=75) == (255, 255))
	require(m.sample(250, 220, dt=125) == (255, 255))
	for _ in range(3):
		m.sample(2000, 600)
	require(m.ready(0) and m.ready(1) and m.arm.call("extrusion_ready", HEAT, m.now))
	require(not m.arm.call("extrusion_ready", HEAT, m.now+126))
	require(not m.call("ready", 1, m.now+126))
	m.sample(1989, 600)
	require(not m.ready(0) and not m.arm.call("extrusion_ready", HEAT, m.now))
	m.target(0, 1700)
	require(m.sample(1970, 600)[0] == 0)
	for _ in range(3):
		m.sample(1699, 600)
	require(m.ready(0) and not m.arm.call("extrusion_ready", HEAT, m.now))
	m.sample(1700, 600)
	require(m.arm.call("extrusion_ready", HEAT, m.now))
	m.target(0, 0)
	m.target(1, 0)
	require(m.read()[-4:] == (0,)*4)
	m.start(tool=(1, 189, 10000, 1000, 0), bed=(0, 96, 0, 0, 0))
	m.target(0, 310)
	m.target(1, 300)
	for i in range(1, 11):
		require(m.sample(210, 200) == (100+i, 96))
	require(m.sample(310, 301) == (10, 96))
	require(m.sample(310, 304) == (10, 0))
	require(m.sample(315, 300) == (4, 0))
	require(m.sample(316, 296)[1] == 96)
	m.start(tool=(1, 255, 1000, 0, 30000))
	m.target(0, 300)
	for n in range(3):
		require(m.sample(205, 200)[0] == 59)
	require(m.sample(205, 200)[0] == 9)


def simulated_plant(m):
	# Illustrative thermal masses with heat loss and a separate sensor lag.
	# The model receives only duty. It cannot see target or controller state.
	m.start()
	m.target(0, 2000)
	m.target(1, 600)
	matter = [21., 20.]
	probe = list(matter)
	peaks = list(matter)
	ready = [0, 0]
	for k in range(2400):
		power = m.sample(*[round(v*10) for v in probe])
		for i, (rise, loss, lag) in enumerate(((3.2, .008, 1.1), (.65, .0035, 2.5))):
			require(0 <= power[i] <= 255)
			matter[i] += .1*(rise*power[i]/255-loss*(matter[i]-20.))
			probe[i] += .1*(matter[i]-probe[i])/lag
			peaks[i] = max(peaks[i], probe[i])
			if not ready[i] and m.ready(i):
				ready[i] = k+1
	print("Synthetic plant, first ready ticks", ready, "peak", [round(v, 2) for v in peaks],
		"end", [round(v, 2) for v in probe])
	require(all(ready) and peaks[0] < 210 and peaks[1] < 65)
	require(abs(probe[0]-200) < 2 and abs(probe[1]-60) < 2)
	m.target(0, 0)
	m.target(1, 0)
	for _ in range(200):
		require(m.sample(*[round(v*10) for v in probe]) == (0, 0))
		for i, (loss, lag) in enumerate(((.008, 1.1), (.0035, 2.5))):
			matter[i] -= .1*loss*(matter[i]-20.)
			probe[i] += .1*(matter[i]-probe[i])/lag
	require(probe[0] < 190 and probe[1] < 59)


def run():
	m = Model(Algorithms("temperature", "temperature", "heat_profile"))
	profiles(m.arm)
	faults(m)
	controls(m)
	simulated_plant(m)
	print("PASS native ARM temperature,", m.cases, "starts and", m.samples, "sensor pairs")


if __name__ == "__main__":
	run()
