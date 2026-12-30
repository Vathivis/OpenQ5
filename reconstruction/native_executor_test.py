# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Synthetic jobs on the standalone native ARM interpreter. No real device."""
from struct import pack, unpack

from machine import SRAM, require
from native_delta_test import Q5, MACHINE, machine, project, geometry
from native_model import Algorithms
from native_temperature_test import TOOL, BED

UNITS = ("executor", "override", "feed", "travel", "path", "delta", "survey", "homing", "temperature", "gcode", "level")
RUN, GAINS = SRAM+0x3000, SRAM+0x2400
IDLE, HOME, FEED, HEAT, DWELL, PAUSE, DONE, STOP = range(8)
MACHINE_FAULT, SYNTAX, UNKNOWN, PARAMETER, POSITION, TEMPERATURE, SWITCH, TIMING, CANCEL, SOURCE = range(1, 11)
LEVEL, REMOVE, PROBE = 8, 9, 11
SWITCHES = (326, 318, 300)


class Runtime:
	def __init__(self, arm, *, now=0, limit=400, profile=Q5, seed=True, gains=TOOL+BED):
		self.arm, self.clock = arm, 1000*now
		self.next_sample = self.clock
		self.axes, self.steps = [0]*4, [0]*4
		self.mass, self.probe = [21., 20.], [21., 20.]
		self.n = self.samples = 0
		arm.set(MACHINE, machine(profile))
		arm.set(GAINS, pack("<10i", *gains))
		arm.set(RUN, b"\xe7"*2048)
		self.started = self.call("init", MACHINE, GAINS, 0, limit, now)
		if self.started and seed:
			self.advance(200000)

	@property
	def now(self):
		return (self.clock//1000) & 0xffffffff

	def call(self, cmd, *args):
		return self.arm.call("exec_"+cmd, RUN, *args, limit=5500000 if cmd == "byte" else 200000)

	def state(self):
		return unpack("<14I", self.arm.memory(RUN, 56))

	def position(self):
		return unpack("<7i3I4B", self.arm.memory(RUN+56, 44))

	def heat(self):
		return unpack("<4I4i2I", self.arm.memory(RUN+100, 40))

	def advance(self, us, *, steady=False):
		end = self.clock+us
		while self.next_sample <= end:
			self.clock = self.next_sample
			self.next_sample += 100000
			power = self.heat()[-2:]
			if self.samples and not steady:
				for i, (rise, loss, lag) in enumerate(((3.2, .008, 1.1), (.65, .0035, 2.5))):
					self.mass[i] += .1*(rise*power[i]/255-loss*(self.mass[i]-20.))
					self.probe[i] += .1*(self.mass[i]-self.probe[i])/lag
			self.samples += 1
			if not self.call("sample", self.now, *(round(v*10) for v in self.probe), 0):
				return False
		self.clock = end
		return True

	def raw(self):
		return sum(1 << i for i in range(3) if self.axes[i] >= SWITCHES[i])

	def tick(self, inputs=None, delta=0, steady=False):
		mode, _, _, delay = self.state()[:4]
		us = delay if mode in (HOME, FEED, LEVEL) else 10000
		if not self.advance(us, steady=steady):
			return False
		contact = self.raw() if inputs is None else inputs
		rc = self.call("tick", self.now, contact, us+delta)
		mask, up = self.state()[4:6]
		if rc:
			require(mask < 16 and not (mask & up & contact), "step at closed limit")
			for i in range(4):
				if mask & (1 << i):
					self.axes[i] += 1 if up & (1 << i) else -1
					self.steps[i] += 1
		else:
			require(not mask)
		self.n += 1
		return rc

	def idle(self, allow_pause=False):
		until = self.clock+320000000
		while self.state()[0] in (HOME, FEED, HEAT, DWELL):
			require(self.clock < until and self.tick(), "cycle", self.state(), self.heat(), self.probe)
		require(self.state()[0] in ((IDLE, DONE, PAUSE) if allow_pause else (IDLE, DONE)), self.state())

	def submit(self, s, end=True):
		for b in s.encode():
			if not self.call("byte", self.now, b):
				return False
		return not end or bool(self.call("byte", self.now, 10))

	def line(self, s):
		require(self.submit(s), s, self.state(), self.heat())
		self.idle()

	def stopped(self, reason):
		data = self.state()
		require(data[0:2] == (STOP, reason), reason, data, self.heat())
		require(data[3:6] == (0, 0, 0) and data[7] == 0 and not self.position()[10])
		require(self.heat()[6:] == (0,)*4)
		require(not self.call("resume", self.now))
		require(not self.submit("G28") and not self.call("tick", self.now, 0, 100))
		require(data == self.state())


def example(a):
	r = Runtime(a, now=0xffffd000)
	for line in ("; Synthetic Q5 job", "G21", "G90", "M83", "T0", "G28 X Y Z", "G92 E0"):
		r.line(line)
	require(r.axes == [140, 140, 140, 0] and not r.raw())
	require(r.position()[:3] == (0, 0, 17322*125) and r.position()[10:] == (1, 0, 1, 0))
	for line in ("M140 S60", "M104 T0 S200", "M190 S60", "M109 S200", "G1 Z5 F1800", "G4 P300",
			"M106 P0 S128", "M117 Offline sample", "G1 X5 Y2 E.3 F900"):
		r.line(line)
	require(r.state()[7] == 128 and b"Offline sample\0" in a.memory(RUN, 2048))
	require(r.axes[3] == 110 and r.position()[6] == 3000)
	for i, height in enumerate(project(geometry(Q5), (400, 160, 400))):
		origin = project(geometry(Q5), (0, 0, 17322))[i]
		require(r.axes[i] == 140+height-origin)
	require(r.submit("M25") and r.state()[0] == PAUSE)
	old = r.axes.copy()
	for _ in range(50):
		require(r.tick() and r.axes == old)
	require(r.call("resume", r.now))
	for line in ("G1 X0 Y0 E.7 F1200", "G1 E-.25 F600", "M400", "M107", "G4 S.2", "M104 S0", "M140 S0"):
		r.line(line)
	require(r.axes[3] == 275 and r.position()[6] == 7500 and not r.state()[7])
	require(r.submit("M84", False) and r.call("byte", r.now, -1))
	require(r.state()[0] == DONE and not r.position()[10] and r.heat()[6:] == (0,)*4)
	require(r.state()[6] == 24 and not r.submit("M104 S200"), r.state())
	print("PASS synthetic ARM stream,", r.state()[6], "commands,", r.n, "events,", r.samples,
		"sensor pairs. Absolute step totals", r.steps)


def interruptions(a):
	bad = 0
	for line, reason in (("G1 X1", POSITION), ("M999", UNKNOWN), ("M112*6", CANCEL),
			("M81", CANCEL), ("G1 X0 X1", SYNTAX), ("M25 P0", PARAMETER),
			("M140 R50", PARAMETER), ("M109 S200 R200", PARAMETER), ("M104 S300", TEMPERATURE),
			("M104 T1 S100", PARAMETER), ("M106 S256", PARAMETER), ("G4 S1 P1", PARAMETER),
			("T2", PARAMETER), ("G28 E1", PARAMETER), ("G28 X*13", SYNTAX),
			("M110 N1.5", SYNTAX), ("N2 G1", SYNTAX), ("G1 "+"A"*180, SYNTAX)):
		r = Runtime(a)
		r.line("M104 S200")
		r.line("M140 S60")
		r.line("M106")
		require(r.advance(100000) and r.heat()[-2:] == (255, 255))
		require(not r.submit(line), line)
		r.stopped(reason)
		bad += 1
	for v in (dict(direction=(1, 0, 1)), dict(steps=(79999, 80000, 80000, 367000))):
		r = Runtime(a, profile=dict(Q5, **v))
		require(not r.started)
		r.stopped(MACHINE_FAULT)
		bad += 1
	for phase in (HOME, FEED, HEAT, DWELL, PAUSE, IDLE):
		r = Runtime(a)
		if phase == FEED:
			r.line("G28")
		r.line("M104 S200")
		r.line("M140 S60")
		require(r.advance(100000))
		if phase != IDLE:
			require(r.submit({HOME: "G28", FEED: "G1 Z200", HEAT: "M109 R200",
				DWELL: "G4 P2000", PAUSE: "M25"}[phase]))
		require(r.state()[0] == phase)
		for _ in range(10):
			require(r.tick())
		require(not r.tick(16))
		r.stopped(CANCEL)
		bad += 1
	return bad


def boundaries(a):
	bad = 0
	for line, reason in (("G28", TEMPERATURE), ("M112", CANCEL)):
		r = Runtime(a, seed=False)
		require(r.advance(100000) and not r.submit(line))
		r.stopped(reason)
		bad += 1
	r = Runtime(a, limit=325)
	require(r.submit("G28"))
	while r.state()[0] == HOME:
		if not r.tick():
			break
	r.stopped(SWITCH)
	bad += 1
	for fault, reason in (("bad-adc", TEMPERATURE), ("stale", TEMPERATURE), ("limit", SWITCH),
			("miss", TIMING), ("cold", POSITION), ("lost-source", SOURCE), ("disabled", POSITION)):
		r = Runtime(a)
		r.line("G28")
		r.line("M104 S200")
		require(r.advance(100000))
		if fault == "cold":
			require(not r.submit("G1 E.5"))
		elif fault == "disabled":
			r.line("M84")
			require(not r.submit("G1 X1"))
		else:
			require(r.submit("G1 Z200") and r.tick())
			if fault == "bad-adc":
				require(not r.call("sample", r.now+100, 240, 200, 2))
			elif fault == "stale":
				require(not r.call("tick", r.now+126, 0, r.state()[3]))
			elif fault == "limit":
				require(not r.tick(4))
			elif fault == "miss":
				require(not r.tick(delta=201))
			else:
				require(not r.submit("G28"))
		r.stopped(reason)
		bad += 1
	r = Runtime(a)
	r.line("G28")
	require(r.submit("G1 Z200"))
	require(r.call("pause", r.now))
	r.idle(allow_pause=True)
	require(r.state()[0] == PAUSE and r.position()[2] == 2000000)
	require(r.call("resume", r.now))
	# EOF after an unterminated move must include its last event and
	# remove both heater targets, even without explicit end commands.
	r.line("M104 S200")
	r.line("M140 S60")
	r.line("M106")
	require(r.submit("G1 Z199", False) and r.call("byte", r.now, -1))
	before = r.axes.copy()
	r.idle()
	require(r.axes[:3] == [v-80 for v in before[:3]])
	require(r.state()[0] == DONE and not r.state()[7] and r.heat()[6:] == (0,)*4)
	r = Runtime(a)
	require(r.submit("M25"))
	require(r.advance(59900000, steady=True))
	require(not r.advance(100000, steady=True))
	r.stopped(TIMING)
	bad += 1
	r = Runtime(a)
	require(r.submit("M109 S200"))
	require(r.advance(19900000, steady=True))
	require(not r.advance(100000, steady=True))
	r.stopped(TEMPERATURE)
	bad += 1
	return bad


def run():
	arm = Algorithms("executor", *UNITS)
	example(arm)
	total = interruptions(arm)+boundaries(arm)
	print("PASS", total, "stopped streams, pause at move boundary and shutdown at final EOF")


if __name__ == "__main__":
	run()
