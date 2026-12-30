# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Check speed and flow changes against a separate four-axis scheduler."""
from struct import pack, unpack

from machine import require
from native_delta_test import setup, POS, DELTA, MACHINE
from native_executor_test import Runtime, RUN, UNITS, FEED, IDLE, PAUSE, PARAMETER, POSITION, CANCEL, SYNTAX
from native_feed_test import START, schedule
from native_model import Algorithms
from native_pulse_queue_test import QUEUE


def run():
	a = Algorithms("override", *UNITS, "pulse_queue")
	geometry = setup(a)
	total = 0

	def ready(hot=False):
		r = Runtime(a)
		a.set(POS, pack("<3i", *START))
		require(a.call("locate", RUN+56, DELTA, MACHINE, POS))
		if hot:
			r.line("M109 S200")
		return r

	def move(r, code, target, steps, rate):
		nonlocal total
		before = r.position()
		require(r.submit(code))
		for event in schedule(geometry, target, steps, rate):
			require(r.position() == before and r.state()[0] == FEED)
			delay = r.state()[3]
			require(r.tick(inputs=0, steady=True))
			require((delay, *r.state()[4:6]) == event, code, event, r.state())
			total += 1
		require(r.state()[0] == IDLE)

	for value, speed in ((-1, 25), (25, 25), (89, 89), (100, 100), (500, 500), (999, 500)):
		r = ready()
		r.line("M220 S"+str(value))
		move(r, "G1 X5 F600", (400, 0, 800), 0, 6*speed)
		require(r.position()[7] == 600)
	r = ready()
	r.line("M220 S500")
	move(r, "G1 X5 F5000", (400, 0, 800), 0, 12000)
	require(r.position()[7] == 5000)

	r = ready(True)
	for line in ("G92 E100", "M220 S75", "M221 T0 S125"):
		r.line(line)
	move(r, "G1 E101 F240", START, 458, 180)
	require(r.position()[6:8] == (1010000, 240))
	move(r, "G1 E100", START, -458, 180)
	require(r.axes[3] == 0 and r.position()[6:8] == (1000000, 240))
	r.line("M220")
	r.line("M221")
	move(r, "G1 E101", START, 367, 240)
	require(r.axes[3] == 367 and r.position()[7] == 240)
	r.line("M221 S999")
	r.line("M220 S50")
	move(r, "G1 Y3 E102 F800", (0, 240, 800), 734, 400)
	require(r.position()[6:8] == (1020000, 800))

	r = ready(True)
	r.line("M83")
	r.line("M221 S0")
	# Four one-step requests must still produce a step at 25 percent.
	for i in range(4):
		r.line("G1 E0.003 F300")
		require(r.axes[3] == (i+1)//4, i)
	r.line("G92 E0")
	r.line("M221 S103")
	for i in range(1000):
		require(r.submit("G1 E.001"))
		while r.state()[0] == FEED:
			require(r.tick(inputs=0, steady=True))
		require(r.axes[3] == 1+((i+1)*367//1000)*103//100)
	require(r.position()[6] == 10000 and r.axes[3] == 379)

	# Buffer the adjusted move. The logical feed and E can change only
	# after the last event has been acknowledged and the queue closed.
	r = ready(True)
	r.line("M220 S90")
	r.line("M221 S80")
	before = r.position()
	require(r.submit("G1 Y2 E.5 F600"))
	a.set(QUEUE, bytes(2100))
	def pulse(op, *args):
		return a.call("pulses_"+op, QUEUE, *args, limit=500000)
	require(pulse("begin", RUN))
	for i, event in enumerate(schedule(geometry, (0, 160, 800), 146, 540)):
		if not i%20:
			require(pulse("fill", 60, r.now))
		p = pulse("front")
		require(p and unpack("<IBB", a.memory(p, 6)) == event)
		require(r.advance(event[0], steady=True) and pulse("allow", 0, 1) and pulse("ack"))
		require(r.position() == before)
		total += 1
	require(pulse("end", r.now, 0) and r.position()[6:8] == (5000, 600))

	for code in ("M221 S81.2", "M220 S100.5", "M221 T1", "M220 T0", "M221 X2", "M220 R"):
		r = ready()
		require(not r.submit(code))
		r.stopped(PARAMETER if code != "M220 R" else SYNTAX)
	for hot, setting, code in ((False, "M221 S25", "G1 E.001"), (True, "M221 S200", "G1 E1001"),
			(False, "M220 S25", "G1 X1 F1")):
		r = ready(hot)
		r.line(setting)
		require(not r.submit(code))
		r.stopped(POSITION)
	r = ready()
	r.line("M220 S60")
	require(r.submit("G1 Z8 F300") and r.call("pause", r.now))
	r.idle(allow_pause=True)
	require(r.state()[0] == PAUSE and r.position()[7] == 300 and r.call("resume", r.now))
	require(not r.submit("M112"))
	r.stopped(CANCEL)
	print("PASS M220 and M221,", total, "events, 1000 fractional requests, limits, buffering and stops", flush=True)


if __name__ == "__main__":
	run()
