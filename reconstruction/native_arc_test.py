# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Verify XY arcs against double-precision geometry and separate tower calculations."""
from math import atan2, ceil, cos, dist, hypot, isqrt, pi, sin, sqrt, tau
from random import Random
from struct import pack, unpack

from machine import SRAM, require
from native_delta_test import setup, POS, DELTA, MACHINE, project
from native_executor_test import RUN, UNITS, Runtime, IDLE, FEED, POSITION, PARAMETER, SWITCH
from native_feed_test import START
from native_model import Algorithms
from native_path_test import LINE, PATH, SEG, SURVEY

SPEC, ARC, POINT = SRAM+0x1000, SRAM+0x1040, SRAM+0x1100


def reference(start, end, spec):
	i, j, radius, clockwise = spec
	dx, dy = (y-x for x, y in zip(start[:2], end[:2]))
	if radius:
		h = sqrt((radius/125)**2/(dx*dx+dy*dy)-.25)
		if (radius < 0) != bool(clockwise):
			h = -h
		i, j = dx/2-dy*h, dy/2+dx*h
	else:
		i, j = i/125, j/125
	r = hypot(i, j)
	begin = atan2(-j, -i)
	span = (atan2(dy-j, dx-i)-begin)%tau
	if clockwise:
		span -= tau
	elif not span:
		span = tau
	def at(t):
		angle = begin+t*span
		return start[0]+i+r*cos(angle), start[1]+j+r*sin(angle), start[2]
	return r, span, at


def shape(a, p, q, spec, feed=1800, acceleration=300):
	a.set(LINE, pack("<6iII", *p, *q, feed, acceleration))
	a.set(SPEC, pack("<3iI", *spec))
	return a.call("arc_setup", ARC, LINE, LINE+12, SPEC)


def geometry(a):
	rng = Random(1073)
	worst = 0
	checked = 0
	for clockwise in (0, 1):
		for _ in range(75):
			x, y = rng.randrange(-2600, 2601), rng.randrange(-2600, 2601)
			end = (x, y, 800)
			for sign in (1, -1):
				radius = rng.randint(ceil(hypot(x, y)*62.5)+1, 1000000)
				spec = 0, 0, sign*radius, clockwise
				require(shape(a, START, end, spec), end, spec)
				r, sweep, fn = reference(START, end, spec)
				i, j, span, steps, length = unpack("<iiiII", a.memory(ARC, 20))
				require(abs(span*pi/180000-sweep) < .00005 and abs(steps-r) < 1.1, span, sweep, steps, r)
				require(abs(length-r*abs(sweep)) < 1.7)
				for k in range(1, 10):
					a.call("arc_point", ARC, LINE, k, 10, POINT)
					actual = unpack("<3i", a.memory(POINT, 12))
					error = dist(actual, fn(k/10))
					worst = max(worst, error)
					require(error < 1.4, k, actual, fn(k/10), spec, i, j, span)
					checked += 1
	print(f"PASS {checked} interior radius points, maximum error {worst/80:.5f} mm", flush=True)


def paths(a, d):
	segments = 0
	for cw in (0, 1):
		for p, q, i, j, r in (
				(START, (1600, 0, 800), 800, 0, 0),
				(START, (800, 800, 800), 0, 800, 0),
				(START, START, 800, 0, 0),
				(START, START, 4, 0, 0),
				(START, (1600, 0, 800), 0, 0, 800),
				(START, (960, 0, 800), 0, 0, 800),
				(START, (960, 0, 800), 0, 0, -800),
				((7600, 0, 800), (7600, 0, 800), -7600, 0, 0)):
			spec = (125*i, 125*j, 125*r, cw)
			require(shape(a, p, q, spec, 12000, 1000))
			radius, span, fn = reference(p, q, spec)
			length = ceil(abs(span)*radius)
			count = max(2, ceil(length/min(40, isqrt(4*int(radius)))))
			require(a.call("path_curve", PATH, DELTA, 0, LINE, SPEC, limit=9000000), p, q, spec)
			old = project(d, p)
			speed = min(16000, isqrt(40000*int(radius)))
			for n in range(1, count+1):
				require(a.call("path_next", PATH, SEG) == 1, n, length, count, spec)
				*change, us = unpack("<3iI", a.memory(SEG, 16))
				next_towers = tuple(x+y for x, y in zip(old, change))
				if n == count:
					require(next_towers == project(d, q))
				else:
					a.call("arc_point", ARC, LINE, n, count, POINT)
					actual = unpack("<3i", a.memory(POINT, 12))
					require(dist(actual, fn(n/count)) < .95 and project(d, actual) == next_towers)
				start, end = (n-1)*length//count, n*length//count
				def v(s):
					return min(speed, isqrt(80000*min(s, length-s)))
				duration = ceil(2000000*(end-start)/(v(start)+v(end)))
				require(us == max(duration, max(1, *map(abs, change))*200), n, us, duration, spec)
				old = next_towers
				segments += 1
			require(not a.call("path_next", PATH, SEG))
	# Both endpoints are valid. The far side of this circle crosses the
	# printable radius. The path must fail before any segment can escape.
	require(shape(a, START, START, (600000, 0, 0, 0)))
	require(not a.call("path_curve", PATH, DELTA, 0, LINE, SPEC, limit=5000000))
	require(not a.call("path_next", PATH, SEG))
	# A constant map must change the height at every node of the circle.
	require(shape(a, START, (1600, 0, 800), (100000, 0, 0, 1)))
	a.set(SURVEY, pack("<HH169h", 5, 0, *([13]*169))+bytes(350))
	require(a.call("path_curve", PATH, DELTA, SURVEY, LINE, SPEC, limit=5000000))
	require(unpack("<3i", a.memory(PATH+40, 12)) == project(d, (0, 0, 813)))
	for _ in range(100):
		if not a.call("path_next", PATH, SEG):
			break
	else:
		raise AssertionError("Arc did not terminate")
	require(unpack("<3i", a.memory(PATH+40, 12)) == project(d, (1600, 0, 813)))
	print("PASS", segments, "arc segments, tower targets, rates, map and interior rejection", flush=True)


def circle_events(d):
	for span, mask, _ in signed_circle_events(d):
		yield span, mask


def signed_circle_events(d):
	# A 4 mm counterclockwise circle with a center at X4 Y0 and no E.
	r = 4*80
	length = ceil(tau*r)
	n = ceil(length/min(40, isqrt(4*r)))
	acceleration = 300*80//2
	limit = isqrt(acceleration*r)
	def velocity(k):
		return min(1800*80//60, limit, isqrt(2*acceleration*min(k, length-k)))

	last = project(d, START)
	for i in range(1, n+1):
		angle = tau*i/n
		point = (round(r*(1-cos(angle))), round(-r*sin(angle)), START[2])
		dest = project(d, point)
		delta = [y-x for x, y in zip(last, dest)]
		positive = sum(1 << j for j, v in enumerate(delta) if v > 0)
		begin, end = length*(i-1)//n, length*i//n
		span = ceil(2000000*(end-begin)/(velocity(begin)+velocity(end)))
		count = max(1, *map(abs, delta))
		span = max(span, count*200)
		for k in range(count):
			mask = 0
			for j, v in enumerate(delta):
				if (k*abs(v)+count//2)//count != ((k+1)*abs(v)+count//2)//count:
					mask |= 1 << j
			yield (k+1)*span//count-k*span//count, mask, positive
		last = dest


def execution(a):
	def ready():
		r = Runtime(a)
		a.set(POS, pack("<3i", *START))
		require(a.call("locate", RUN+56, DELTA, MACHINE, POS))
		return r

	r = ready()
	r.line("M109 S200")
	r.line("M220 S75")
	r.line("M221 S80")
	total = 0
	def arc(line, dest, e):
		nonlocal total
		before, origin = r.position(), r.axes.copy()
		require(r.submit(line) and r.state()[0] == FEED, line, r.state())
		while r.state()[0] == FEED:
			require(r.position() == before and r.tick(inputs=0, steady=True))
			total += 1
			require(total < 20000)
		require(r.state()[0] == IDLE and r.position()[:3] == tuple(t*125 for t in dest), line)
		d = setup(a)
		start = project(d, [v//125 for v in before[:3]])
		end = project(d, dest)
		require([c-b for b, c in zip(origin, r.axes)] == [*(b-a for a, b in zip(start, end)), e])
	arc("G2 X12 Y0 I6 E1 F900", (960, 0, 800), 293)
	arc("G3 X0 Y0 R10 E0 F600", START, -293)
	arc("G3 J3", START, 0)
	r.line("G92 X3 Y3")
	arc("G2 X15 Y3 R-10", (960, 0, 800), 0)
	r.line("G91")
	arc("G2 X-12 Y0 I-6", START, 0)
	r.line("G20")
	arc("G3 X1 I.5 F20", (2032, 0, 800), 0)
	require(r.position()[7] == 508)

	for code, why in (
			("G2 X1", PARAMETER), ("G2 X2 I1 R1", PARAMETER), ("G3 X2 I1 K1", PARAMETER),
			("G2 Z12 I1", PARAMETER), ("G2 X.001 I1", POSITION), ("G2 X1 R0", POSITION),
			("G3 R1", POSITION), ("G3 X5 R2", POSITION), ("G3 X1 I0 J0", POSITION),
			("G2 X10 I1", POSITION), ("G3 X1 R500", POSITION), ("G2 X105 I52.5 E.1", POSITION),
			("G3 I60", POSITION), ("G3 I-214748", POSITION), ("G3 I1 F12001", POSITION)):
		r = ready()
		require(not r.submit(code) and r.axes == [0]*4, code)
		r.stopped(why)
	r = ready()
	require(r.submit("G2 X5 I2.5") and r.tick(inputs=0))
	require(not r.tick(inputs=4))
	r.stopped(SWITCH)
	r = Runtime(a)
	require(not r.submit("G2 X2 I1"))
	r.stopped(POSITION)
	print("PASS six interpreted arcs,", total, "events, 15 rejected forms, unknown position and limit stop", flush=True)


def run():
	a = Algorithms("arc", *UNITS)
	d = setup(a)
	geometry(a)
	paths(a, d)
	execution(a)


if __name__ == "__main__":
	run()
