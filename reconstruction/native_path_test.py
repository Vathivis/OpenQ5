# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Exercise path rejection, timing, coordinated pulses and level correction."""
from math import ceil, dist, isqrt
from random import Random
from struct import pack, unpack

from machine import SRAM, require
from native_delta_test import DELTA, setup, project
from native_model import Algorithms
from native_survey_test import point

LINE, PATH, SEG, DDA, MASK, SURVEY = (SRAM+i for i in (0x700, 0x740, 0x800, 0x840, 0x880, 0x900))


def begin(arm, a, b, feed=1800, acceleration=400, survey=0):
	arm.set(LINE, pack("<6iII", *a, *b, feed, acceleration))
	return arm.call("path_begin", PATH, DELTA, survey, LINE, limit=5000000)


def next_segment(arm):
	result = arm.call("path_next", PATH, SEG)
	require(result in (0, 1))
	if result:
		return unpack("<3iI", arm.memory(SEG, 16))


def ticks(arm, change, duration):
	arm.set(SEG, pack("<3iI", *change, duration))
	require(arm.call("dda_begin", DDA, SEG))
	direction, = unpack("<I", arm.memory(DDA+24, 4))
	require(direction == sum(1 << i for i, d in enumerate(change) if d > 0))
	n = max(1, *map(abs, change))
	current = [0]*3
	elapsed = 0
	for k in range(1, n+1):
		interval = arm.call("dda_next", DDA, MASK)
		mask, = unpack("<I", arm.memory(MASK, 4))
		require(interval >= 200 and 0 <= mask < 8)
		for axis in range(3):
			if mask & (1 << axis):
				current[axis] += 1 if direction & (1 << axis) else -1
			require(abs(current[axis]*n-change[axis]*k)*2 <= n)
		elapsed += interval
		require(0 <= k*duration-n*elapsed < n)
	require(not arm.call("dda_next", DDA, MASK) and arm.memory(MASK, 4) == bytes(4))
	require(tuple(current) == change and elapsed == duration)
	return n


def rounded(numerator, n):
	value = (2*abs(numerator)+n)//(2*n)
	return -value if numerator < 0 else value


def reference(d, a, b, feed, acceleration, adjust):
	length = ceil(dist(a, b))
	n = 1 if length == 1 else max(2, ceil(length/40))
	def at(i):
		xyz = [rounded(a[j]*(n-i)+b[j]*i, n) for j in range(3)]
		xyz[2] += adjust
		return project(d, xyz)
	def speed(x):
		return min(feed*80//60, isqrt(2*acceleration*80*min(x, length-x)))
	last = at(0)
	for i in range(1, n+1):
		dest = at(i)
		require(dest is not None, a, b, i)
		steps = tuple(y-x for x, y in zip(last, dest))
		left, right = (i-1)*length//n, i*length//n
		if length == 1:
			dt = max(1e6/(feed*80//60), 2e6/isqrt(acceleration*80))
		else:
			dt = 2e6*(right-left)/(speed(left)+speed(right))
		yield (*steps, max(ceil(dt), max(1, *map(abs, steps))*200))
		last = dest


def run():
	arm = Algorithms("path", "path", "delta", "survey")
	d = setup(arm)
	rng = Random(501)
	segments = events = paths = 0

	def verify(a, b, feed=1800, acceleration=400, survey=0, adjust=0, pulses=False):
		nonlocal segments, events, paths
		require(begin(arm, a, b, feed, acceleration, survey), a, b)
		paths += 1
		out = []
		for wanted in reference(d, a, b, feed, acceleration, adjust):
			got = next_segment(arm)
			require(got == wanted, a, b, got, wanted)
			segments += 1
			if pulses:
				events += ticks(arm, got[:3], got[3])
			out.append(got)
		require(next_segment(arm) is None)
		return out

	o = (0, 0, 800)
	verify(o, (0, 0, 801), pulses=True)
	verify(o, (0, 0, 802), feed=1, acceleration=1, pulses=True)
	verify(o, (0, 0, 5600), pulses=True)
	verify((0, 0, d[-1]), (0, 0, 0))
	verify(o, (-1121, 142, 543), 12000, 1000, pulses=True)
	verify(o, (80, -1, 799), 60, 200, pulses=True)
	# A constant map gives a separate, exact check of the compensated Z.
	arm.set(SURVEY, pack("<HH25h", 5, 0, *([37]*25))+bytes(700))
	verify(o, (3630, -1800, 1200), survey=SURVEY, adjust=37, pulses=True)
	# Exercise a full serpentine route and all transitions between rings.
	last = o
	for i in range(169):
		x, y, _ = point(13, 89, i)
		dest = x, y, 1880
		verify(last, dest, 2400, 300)
		last = dest
	verify(last, o)
	for _ in range(24):
		a, b = [tuple(rng.randint(-3500, 3500) for _ in range(2))+(rng.randint(80, 12000),)
			for _ in range(2)]
		forward = verify(a, b)
		backward = verify(b, a)
		require([tuple(-x for x in s[:3]) for s in forward] == [s[:3] for s in reversed(backward)])
	# Both endpoints fit. The rear tower would exceed its ceiling halfway.
	a, b = (-4800, 3200, 16400), (4800, 3200, 16400)
	require(project(d, a) and project(d, b) and project(d, (0, 3200, 16400)) is None)
	for args in ((a, b), (o, o), (o, a, 0), (o, b, 12001), (o, b, 1200, 1001),
			(o, b, 1200, 0), ((2**31-1, 0, 0), o), (o, (0, 0, -1)),
			(o, (0, 0, d[-1]), 1200, 250, SURVEY)):
		require(begin(arm, o, (1, 2, 803)))
		require(not begin(arm, *args) and next_segment(arm) is None, args)
	# A one-step interval is still required for zero movement on all towers.
	events += ticks(arm, (0, 0, 0), 201)
	for _ in range(96):
		deltas = tuple(rng.randint(-130, 130) for _ in range(3))
		events += ticks(arm, deltas, max(map(abs, deltas))*200+rng.randint(0, 9999))
	for bad in ((-2**31, 0, 0, 0xffffffff), (0, 0, 65536, 0xffffffff),
			(0, 0, 0, 0), (0, -2, 3, 599)):
		arm.set(SEG, pack("<3iI", 1, 1, 1, 500))
		require(arm.call("dda_begin", DDA, SEG))
		arm.set(SEG, pack("<3iI", *bad))
		require(not arm.call("dda_begin", DDA, SEG))
		require(not arm.call("dda_next", DDA, MASK) and arm.memory(MASK, 4) == bytes(4))
	print(f"PASS {paths} paths, {segments} segments, {events} scheduled ticks, "
		"interior ceiling, compensation, invalid paths and timer limits")


if __name__ == "__main__":
	run()
