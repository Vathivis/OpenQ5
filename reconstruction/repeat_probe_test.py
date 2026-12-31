"""Exercise both contacts in the DEV-17 ARM probe code without a printer."""
from struct import pack, unpack

from machine import require
from native_center_test import ORIGIN, PROBE, STATE, STEP
from native_delta_test import DELTA, MACHINE, POS, Q5, geometry, machine
from native_model import Algorithms


def run():
	arm = Algorithms("repeat-probe-test", "center", revision=17)

	def state():
		return unpack("<12I", arm.memory(STATE, 48))

	def check(result, expected=""):
		message = arm.m.string(result).decode("ascii") if result else ""
		require(message == expected, message, expected, state())

	def setup(origin=1880):
		# Deliberately keep stale down/up, contact, latch and sample data.
		arm.set(STATE, b"\xff"*48)
		if origin == 16682:
			arm.set(MACHINE, machine(Q5))
			arm.set(DELTA, pack("<17i", *geometry(Q5)))
			arm.set(POS, pack("<3i", *ORIGIN))
			arm.call("center_setup", STATE, DELTA, MACHINE)
			require(state() == (1,)+(0,)*11, state())
			arm.set(STATE+4, pack("<I", 1))
			check(arm.call("center_start", STATE, POS))
		else:
			arm.call("probe_begin", STATE, origin)
		require(state()[2:] == (1, 0, 0, 0, 0, 0, 0, origin, 0, 0), state())

	def tick(raw, mask=0, expected=""):
		before = state()
		arm.set(STEP, b"\xff"*4)
		check(arm.call("center_tick", STATE, raw, STEP), expected)
		require(arm.memory(STEP, 4) == pack("<I", mask), "Pulse mismatch", before, raw, state())
		require(state()[3:5] == before[3:5], "Advanced before pulse", before, state())
		if mask:
			phase = before[2]
			require(phase == state()[2] and phase in (1, 2), "Pulse on direction change", before, state())
			arm.set(STATE+8+4*phase, pack("<I", before[phase+2]+1))

	def poll(raw, expected=""):
		check(arm.call("center_poll", STATE, raw), expected)

	def period(want):
		require(arm.call("probe_period", STATE) == want, "Wrong step period", state(), want)

	def contact(z, *, late=False, settle=False):
		# Move to the final two steps. The full motion tests count the
		# whole stroke. Here the last step can be held by the pin recheck.
		_, _, phase, down, up, _, _, _, _, start, first, repeat = state()
		require(phase == 1 and start-down+up >= z+2, state())
		arm.set(STATE+12, pack("<I", start+up-z-2))
		period(12000 if repeat else 4000)
		tick(0, 7)
		tick(0, 7)
		if late:
			# A poll sees contact between two scheduled samples. Even
			# if the next sample is open there can be no downward step.
			poll(PROBE)
			tick(0)
		if settle:
			for value in (PROBE, 0, PROBE, PROBE, 0):
				tick(value)
		for _ in range(3):
			tick(PROBE)
		read = state()
		require(read[2] == 2 and read[10] == (first if repeat else z), read)
		require(read[5] == (z if repeat else 0), "First contact became a measurement", read)
		period(4000)

	def backoff(first, delayed=False):
		require(state()[10] == first and not state()[11], state())
		for i in range(160):
			tick(PROBE if delayed or i < 2 else 0, 7)
		require(state()[4] == 160 and state()[2] == 2, state())
		for _ in range(3 if delayed else 1):
			tick(0)
		require(state()[2] == state()[11] == 1 and not state()[5], state())
		period(12000)

	for origin in (1880, 16682):
		for first, second in ((1547, 1546), (1540, 1560), (1540, 1520), (1540, 1521), (1440, 1440), (1640, 1640)):
			setup(origin)
			contact(first, late=first == 1547, settle=first == 1540)
			backoff(first, delayed=second == 1520)
			contact(second, late=second == 1521, settle=second == 1546)
			down = origin+160-second
			require(state()[3:6] == (down, 160, second), state())
			arm.set(STATE+16, pack("<I", down-4))
			for _ in range(4):
				tick(0, 7)
			tick(0)
			require(state()[2:6] == (3, down, down, second), state())
			tick(0, expected="CENTER STATE")
	for repeat in (False, True):
		def approach():
			setup()
			if repeat:
				contact(1540)
				backoff(1540)
		approach()
		arm.set(STATE+12, pack("<I", 1880+160*repeat-(1561 if repeat else 1641)))
		tick(PROBE, expected="CENTER REPEAT" if repeat else "CENTER EARLY")
		approach()
		arm.set(STATE+12, pack("<I", 1880+160*repeat-(1520 if repeat else 1440)))
		tick(0, expected="CENTER REPEAT" if repeat else "CENTER MISS")
		approach()
		arm.set(STATE+12, pack("<I", 340+160*repeat))
		poll(PROBE)
		for _ in range(8):
			tick(0)
		tick(PROBE, expected="CENTER BOUNCE")
		approach()
		contact(1540)
		for _ in range(3):
			tick(0, 7)
		poll(PROBE, "CENTER RECONTACT")
		approach()
		contact(1540)
		arm.set(STATE+16, pack("<I", 159+160*repeat))
		tick(PROBE, 7)
		poll(PROBE, "CENTER STUCK")
		for active in (1, 2, 4, 9, 16):
			approach()
			tick(active, expected="CENTER SWITCH")
	setup()
	contact(1640)
	backoff(1640)
	arm.set(STATE+12, pack("<I", 1880+160-1641))
	tick(PROBE, expected="CENTER EARLY")
	print("PASS two ARM probe origins, both 20-step limits, delayed release, no first height, no extra descent")


if __name__ == "__main__":
	run()
