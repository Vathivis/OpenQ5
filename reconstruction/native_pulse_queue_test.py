# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Verify asynchronous feed preparation and acknowledgement in standalone ARM code."""
from struct import pack, unpack

from machine import SRAM, require
from native_delta_test import setup, POS, DELTA, MACHINE
from native_executor_test import Runtime, RUN, UNITS, FEED, IDLE, TEMPERATURE, TIMING, CANCEL, SWITCH
from native_feed_test import START, schedule
from native_model import Algorithms

QUEUE = SRAM+0x4200


def plan(a, code, warm=False):
	r = Runtime(a, now=0xfffe2000)
	a.set(POS, pack("<3i", *START))
	require(a.call("locate", RUN+56, DELTA, MACHINE, POS))
	if warm:
		r.line("M109 S200")
		require(a.call("extrusion_ready", RUN+100, r.now), r.heat())
	a.set(QUEUE, bytes(2100))
	require(r.submit(code) and r.state()[0] == FEED, code, r.state())
	require(a.call("pulses_begin", QUEUE, RUN))
	require(not a.call("pulses_begin", QUEUE, RUN))
	return r


def run():
	a = Algorithms("pulse_queue", *UNITS, "pulse_queue")
	d = setup(a)

	def call(op, *args):
		return a.call("pulses_"+op, QUEUE, *args, limit=500000 if op == "fill" else 200000)

	total = 0

	def move(code, to, extrusion, speed):
		nonlocal total
		r = plan(a, code, bool(extrusion))
		before = r.position()
		expected = list(schedule(d, to, extrusion, speed))
		require(call("fill", 0, r.now) and not call("count"))
		require(call("fill", 512, r.now))
		require(call("count") == min(256, len(expected)))
		for i, event in enumerate(expected):
			if i%50 == 10:
				require(call("fill", 57, r.now))
			addr = call("front")
			require(addr and addr == call("front"))
			got = unpack("<I4B", a.memory(addr, 8))
			require(got == (*event, int(i+1 == len(expected)), int(bool(extrusion))), i, got, event)
			require(r.advance(got[0]))
			require(call("allow", 0, int(bool(extrusion))))
			require(call("ack"))
			require(r.position() == before and r.state()[0] == FEED)
			total += 1
		require(not call("front") and not call("count"))
		require(call("end", r.now, 0) and r.state()[0] == IDLE)
		require(not call("end", r.now, 0) and not call("front"))
		require(r.position()[:3] == tuple(t*125 for t in to) and r.state()[4:6] == (0, 0))
		require(int(r.position()[6]*367/10000) == extrusion)

	move("G1 X18 Y-5 Z9 E1.04 F1800", (1440, -400, 720), 381, 1800)
	move("G1 X.1 E2 F600", (8, 0, 800), 734, 600)
	move("G1 E-3.1 F2400", START, -1137, 2400)
	move("G1 Z10.0125 F1", (0, 0, 801), 0, 1)
	move("G0 X-9.5 Y5 Z12 F12000", (-760, 400, 960), 0, 12000)
	for failure in ("empty", "last", "unacked", "twice", "overdue", "missed", "unarmed",
			"stop", "limit", "stale", "cold", "late stop", "late limit"):
		last = failure in ("last", "unacked", "late stop", "late limit")
		r = plan(a, "G1 E1 F600" if failure == "cold" else
			"G1 Z10.0125 F600" if last else "G1 X10 F1800", failure == "cold")
		want, final = TIMING, 0
		require(call("fill", 1 if failure == "missed" else 0 if failure == "empty" else 99, r.now))
		if failure == "empty":
			require(not call("front"))
		elif failure == "unarmed":
			require(not call("ack"))
		elif failure == "missed":
			require(not call("allow", 0, 1))
		elif failure == "overdue":
			require(not call("fail", 2))
		elif failure == "stale":
			require(not call("fill", 2, (r.now+126) & 0xffffffff))
			want = TEMPERATURE
		elif failure in ("limit", "stop", "cold"):
			mask, warm, want = {"limit": (4, 1, SWITCH), "stop": (16, 1, CANCEL),
				"cold": (0, 0, TEMPERATURE)}[failure]
			require(not call("allow", mask, warm))
		else:
			require(call("allow", 0, 1))
			if failure == "twice":
				require(not call("allow", 0, 1))
			elif failure != "unacked":
				require(call("ack"))
				if failure == "last":
					require(not call("fail", 2))
				elif failure == "late stop":
					final, want = 16, CANCEL
				elif failure == "late limit":
					final, want = 1, SWITCH
		require(not call("end", r.now, final))
		require(not call("front") and not call("ack"))
		r.stopped(want)
	# This plant reaches the M109 band, then goes 1.2 C above target.
	# During that excursion the producer must reject the buffered E move.
	r = plan(a, "G1 E30 F60", True)
	require(call("fill", 256, r.now))
	require(not r.advance(30000000) and r.heat()[4] > 2010)
	require(not call("front") and not call("allow", 0, 1))
	require(not call("fill", 1, r.now))
	require(not call("end", r.now, 0))
	r.stopped(TEMPERATURE)
	print("PASS buffered ARM feed,", total, "events, wrapping producer, delayed commit and 14 stops", flush=True)


if __name__ == "__main__":
	run()
