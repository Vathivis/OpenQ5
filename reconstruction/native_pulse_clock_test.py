# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Drive the compiled clock with independent compare and elapsed counters."""
from struct import pack, unpack

from machine import SRAM, require
from native_delta_test import setup
from native_executor_test import UNITS, FEED, IDLE, TEMPERATURE, TIMING, CANCEL, SWITCH
from native_feed_test import schedule
from native_model import Algorithms
from native_pulse_queue_test import plan, QUEUE

CLOCK = SRAM+0x5100
MASK = 0xffffff
WAIT, EVENT, DONE, FAULT = range(1, 5)


def run():
	a = Algorithms("pulse_clock", *UNITS, "pulse_queue", "pulse_clock")
	d = setup(a)

	def read():
		return unpack("<10I", a.memory(CLOCK, 40))

	def pulses(op, *args):
		return a.call("pulses_"+op, QUEUE, *args, limit=500000)

	def clock(op, *args):
		return a.call("clock_"+op, CLOCK, *args)

	def start(code, period=0, epoch=0xffff00, warm=False):
		r = plan(a, code, warm)
		a.set(CLOCK, bytes(48))
		require(pulses("fill", 256, r.now))
		if period:
			a.set(pulses("front"), pack("<I", period))
		require(clock("begin", QUEUE, epoch) and not clock("begin", QUEUE, epoch))
		return r

	def line(code, events, override=0, warm=False):
		epoch = 0xffff00
		r = start(code, override, epoch, warm)
		origin = r.clock
		count = elapsed = last_ack = 0
		before = r.position()
		for n, (period, step, positive) in enumerate(events):
			if n%30 == 29:
				require(pulses("fill", 32, r.now))
			finish = elapsed+period
			while True:
				state, compare, due, remaining, mask, direction, completed, interrupts, _, _ = read()
				require((state, mask, completed, interrupts) == (WAIT, 0, n, count))
				require(direction == positive)
				span = (compare-elapsed) & 65535
				require(200 <= span <= 30000 and elapsed+span+remaining == finish)
				elapsed += span
				require((epoch+elapsed) & MASK == due and elapsed > last_ack)
				late = count*17%51
				count += 1
				now = (due+late) & MASK
				require(r.advance(origin+elapsed+late-r.clock))
				result = clock("at", now, 0, int(warm))
				require(r.position() == before and r.state()[0] == FEED)
				if elapsed < finish:
					require(result == WAIT and not read()[4])
					continue
				require(result == EVENT and read()[4] == step)
				width = 5+count%45
				last_ack = elapsed+late+width
				state = clock("ack", (now+width) & MASK, step, 0)
				require(state == (DONE if n+1 == len(events) else WAIT) and not read()[4])
				break
		require(read()[6:8] == (len(events), count))
		require(pulses("end", r.now, 0) and r.state()[0] == IDLE)
		require(elapsed == sum(event[0] for event in events))
		return count

	total = 0
	for period in (200, 201, 29999, 30000, 30001, 30199, 30200, 60001, 65535, 65536, 65537, 17000000):
		total += line("G1 Z10.0125 F600", [(period, 7, 7)], period)
	for code, to, e, rate in (("G1 X18 Y-5 Z9 E1.04 F1800", (1440, -400, 720), 381, 1800),
			("G0 X-9.5 Y5 Z12 F12000", (-760, 400, 960), 0, 12000),
			("G1 Z10.0125 F1", (0, 0, 801), 0, 1)):
		total += line(code, list(schedule(d, to, e, rate)), warm=bool(e))
	for fault in ("early", "late", "wrap", "stop", "probe", "short", "null", "lost", "width",
			"twice", "overrun", "abort", "cold", "ack stop", "ack limit"):
		code = "G1 E.003 F60" if fault == "cold" else "G1 Z10.0125 F600"
		r = start(code, 70000 if fault in ("cold", "probe") else 200, warm=fault == "cold")
		due = read()[2]
		want = TIMING
		if fault in ("early", "late", "wrap"):
			shift = {"early": -1, "late": 51, "wrap": 65536}[fault]
			require(clock("at", (due+shift) & MASK, 0, 1) == FAULT)
		elif fault in ("stop", "probe", "cold"):
			signal, warm, want = {"stop": (16, 1, CANCEL), "probe": (8, 1, SWITCH),
				"cold": (0, 0, TEMPERATURE)}[fault]
			require(clock("at", due, signal, warm) == FAULT)
		elif fault == "abort":
			require(not clock("abort", 5))
			want = CANCEL
		elif fault == "null":
			require(clock("ack", due, 7, 0) == FAULT)
		else:
			require(clock("at", due, 0, 1) == EVENT)
			if fault == "twice":
				require(clock("at", due, 0, 1) == FAULT)
			else:
				delay, actual, inputs = {"short": (8, 3, 0), "lost": (10, 0, 0),
					"width": (161, 7, 0), "overrun": (65536, 7, 0),
					"ack stop": (5, 7, 16), "ack limit": (6, 7, 2)}[fault]
				if inputs:
					want = CANCEL if inputs == 16 else SWITCH
				require(clock("ack", (due+delay) & MASK, actual, inputs) == FAULT)
		require(read()[0] == FAULT and read()[4:7] == (0, 0, 0))
		require(not pulses("end", r.now, 0))
		r.stopped(want)
	# A producer can latch a fault before the compare, between an
	# event and its ack, or after the consumer has selected a successor.
	for phase in ("before", "pending", "next", "direction", "cold edge", "late input"):
		hot = phase == "cold edge"
		r = start("G1 E.01 F60" if hot else "G1 Z10.05 F600", 0, warm=hot)
		due = read()[2]
		if phase == "direction":
			a.set(pulses("front")+5, bytes([0]))
		if phase == "before":
			require(not pulses("fail", 5))
		if phase in ("before", "direction", "cold edge"):
			require(clock("at", due, 0, 0) == FAULT)
		else:
			require(clock("at", due, 0, 1) == EVENT)
			step = read()[4]
			if phase == "pending":
				require(not pulses("fail", 5))
				require(clock("ack", due+8, step, 0) == FAULT)
			else:
				require(clock("ack", due+8, step, 0) == WAIT)
				next_due = read()[2]
				if phase == "next":
					require(not pulses("fail", 5))
				require(clock("at", next_due, 8 if phase == "late input" else 0, 1) == FAULT)
		require(read()[4:6] == (0, 0))
		require(not pulses("end", r.now, 0))
		r.stopped({"direction": TIMING, "cold edge": TEMPERATURE, "late input": SWITCH}.get(phase, CANCEL))
	print("PASS ARM pulse clock,", total, "interrupts, exact deadlines, wraps and 21 stops", flush=True)


if __name__ == "__main__":
	run()
