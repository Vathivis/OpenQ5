# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Drive the native ARM home sequence with three independent virtual switches."""
from itertools import permutations
from struct import pack, unpack

from machine import SRAM, require
from native_delta_test import Q5, MACHINE, DELTA, POS, setup, machine
from native_model import Algorithms

HOME = SRAM+0x1000
CHECK, SEEK, BACK, REPEAT, ALIGN, DONE, FAILED = range(1, 8)
PROFILE, STOP, BLOCKED, RANGE, UNSTABLE, RELEASE, DISAGREE, TIME = range(1, 9)


def header(arm):
	return unpack("<5I", arm.memory(HOME, 20))


def hidden(arm):
	arm.set(POS, b"\x55"*12)
	require(not arm.call("home_position", HOME, POS) and arm.memory(POS, 12) == b"\x55"*12)


def run():
	arm = Algorithms("homing", "delta", "homing")
	d = setup(arm)
	total = ticks = 0

	def simulate(top=(32, 54, 17), fault=0, inject=None, limit=80, trim=(26, 18, 0), speed=30000):
		nonlocal total, ticks
		total += 1
		m = dict(Q5, offset=trim, home=(speed,)*3)
		setup(arm, m)
		arm.set(HOME, b"\xde"*96)
		require(arm.call("home_begin", HOME, DELTA, MACHINE, limit))
		hidden(arm)
		counts = {phase: [0]*3 for phase in range(CHECK, DONE)}
		duration = [0]*DONE
		position = [0, 0, 0]
		fast = (1000000000+80*speed-1)//(80*speed)
		previous = CHECK
		while True:
			phase, cause, step, positive, delay = header(arm)
			require(delay == fast*(1 if phase == SEEK else 3), phase, delay, fast)
			require(not cause and positive == (phase in (SEEK, REPEAT)))
			duration[phase] += 1
			ticks += 1
			require(sum(duration) < limit+1400, "sequence did not terminate")
			raw = sum(1 << i for i in range(3) if position[i] >= top[i])
			if inject:
				raw, delay = inject(phase, duration[phase], raw, delay)
			got = arm.call("home_tick", HOME, raw, delay)
			new, cause, step, positive, after = header(arm)
			require(got == new and step < 8 and (new == phase or not step))
			if got == FAILED:
				require(fault and cause == fault, phase, duration, fault, cause, raw)
				require(not step and not after and not positive)
				hidden(arm)
				require(arm.call("home_tick", HOME, 0, 500) == FAILED)
				require(header(arm) == (FAILED, fault, 0, 0, 0))
				return
			require(not cause and new in (previous, previous+1), phase, new)
			if new == DONE:
				require(not fault and not raw and not after and not positive)
				break
			if new != phase:
				hidden(arm)
			if positive:
				require(not (step & raw), "upward pulse into a contact")
			for i in range(3):
				if step & (1 << i):
					counts[phase][i] += 1
					position[i] += 1 if positive else -1
			previous = new
		require(counts[CHECK] == [0]*3 and counts[SEEK] == list(top), counts)
		require(counts[BACK] == counts[REPEAT] == [160]*3, counts)
		require(counts[ALIGN] == [160+t for t in trim], counts)
		require(position == [p-160-t for p, t in zip(top, trim)])
		require(arm.call("home_position", HOME, POS))
		require(unpack("<3i", arm.memory(POS, 12)) == (0, 0, d[-1]-160))
		require(arm.call("home_tick", HOME, 0, 0) == DONE)
		require(arm.call("home_tick", HOME, 16, 0) == FAILED)
		hidden(arm)

	for top in permutations((1, 23, 80)):
		simulate(top)
	for trim in permutations((0, 2, 160)):
		simulate((48, 48, 48), trim=trim, speed=6000)
	# A brief dropout freezes the tower while the contact settles.
	simulate(inject=lambda p, n, raw, dt: (raw & ~1 if p == SEEK and n == 34 else raw, dt))
	simulate((326, 318, 300), limit=326, speed=1000)
	simulate((32, 54, 17), RANGE, limit=53)
	simulate((0, 54, 17), BLOCKED)
	simulate(fault=BLOCKED, inject=lambda p, n, raw, dt: (1 if p == SEEK else raw, dt))
	simulate(fault=UNSTABLE, inject=lambda p, n, raw, dt: (raw & ~4 if p == SEEK and n > 18 else raw, dt))
	simulate(fault=UNSTABLE, inject=lambda p, n, raw, dt: (raw & ~4 if p == SEEK and n == 21 else raw, dt))
	simulate(fault=DISAGREE, inject=lambda p, n, raw, dt: (raw | 1 if p == REPEAT and n > 100 else raw, dt))
	simulate(fault=RANGE, inject=lambda p, n, raw, dt: (raw & ~4 if p == REPEAT else raw, dt))
	for phase in (BACK, ALIGN):
		for bit in (1, 2, 4):
			simulate(fault=RELEASE, inject=lambda p, n, raw, dt: (raw | bit if p == phase else raw, dt))
		simulate(fault=RELEASE, inject=lambda p, n, raw, dt: (raw | 2 if p == phase and n == 23 else raw, dt))
	for phase in range(CHECK, DONE):
		for bit in (8, 16):
			simulate(fault=STOP, inject=lambda p, n, raw, dt: (raw | bit if p == phase and n == 2 else raw, dt))
		for scale in (0, 3):
			simulate(fault=TIME, inject=lambda p, n, raw, dt: (raw, dt*scale if p == phase and n == 2 else dt))
	setup(arm)
	for patch in (dict(home=(30000,)*2+(0,)), dict(home=(30001,)*3), dict(invert=(0, 1, 0, 1)),
			dict(direction=(1, 1, 255)), dict(dual=(0, 1, 0)), dict(enable=(1, 0, 0, 0)),
			dict(steps=(80000, 80000, 79999, 367000)), dict(offset=(26, 18, 2)), dict(drive=1)):
		arm.set(MACHINE, machine(dict(Q5, **patch)))
		require(not arm.call("home_begin", HOME, DELTA, MACHINE, 320), patch)
		require(header(arm) == (FAILED, PROFILE, 0, 0, 0))
		hidden(arm)
	setup(arm)
	for limit in (0, d[-1]+161, 0xffffffff):
		require(not arm.call("home_begin", HOME, DELTA, MACHINE, limit))
		hidden(arm)
	print("PASS native ARM homing,", total, "sequences,", ticks, "samples, 12 profile and travel limits")


if __name__ == "__main__":
	run()
