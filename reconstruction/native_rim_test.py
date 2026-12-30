# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Check DEV-14 straight paths near the round bed and full-precision map transitions."""
from itertools import product
from math import ceil, dist
from struct import pack, unpack

from machine import SRAM, require
from native_arc_test import SPEC, shape
from native_buffered_test import Player
from native_correction_test import MAP, survey
from native_delta_test import DELTA, MACHINE, POS, project, setup
from native_executor_test import RUN, POSITION, SWITCH, Runtime, UNITS
from native_model import Algorithms
from native_path_test import LINE, PATH, SURVEY, begin, next_segment, rounded
from native_preview_test import VIEW, FINISHED, REJECTED, RUNNING
from native_travel_test import LIMIT


def nearest(x, y, n, radius):
	# Compare the four corners by exact squared distance. Retain the
	# usual nearest integer whenever it is within the bed envelope.
	a, b = rounded(x, n), rounded(y, n)
	if a*a+b*b <= radius*radius:
		return a, b
	valid = [(u, v) for u, v in product(range(x//n, -(-x//n)+1), range(y//n, -(-y//n)+1))
		if u*u+v*v <= radius*radius]
	# At equal distance, change as few rounded coordinates as possible,
	# then prefer changing X. The same point must win in reverse.
	return min(valid, key=lambda p: ((p[0]*n-x)**2+(p[1]*n-y)**2,
		(p[0] != a)+(p[1] != b), p[1] != b))


def chord(arm, d, a, b, adjust):
	require(begin(arm, a, b, survey=SURVEY if adjust else 0), a, b)
	n = max(2, ceil(dist(a, b)/40))
	last = project(d, (*a[:2], a[2]+adjust))
	changes = []
	for i in range(1, n+1):
		xy = nearest(*(a[j]*(n-i)+b[j]*i for j in (0, 1)), n, d[-2])
		z = rounded(a[2]*(n-i)+b[2]*i, n)
		dest = project(d, (*xy, z+adjust))
		step = next_segment(arm)
		require(dest and step and step[:3] == tuple(t-s for s, t in zip(last, dest)), a, b, i, step, dest)
		changes.append(step[:3])
		last = dest
	require(last == project(d, (*b[:2], b[2]+adjust)) and next_segment(arm) is None)
	return changes


def paths(arm):
	d = setup(arm)
	arm.set(SURVEY, survey(11))
	# Integer endpoints near the radius. Cover a half-step tie, and
	# thirds where one or both inward choices fit, in every quadrant.
	pairs = ((5939, 5940, 5940, 5939), (0, 8400, 4, 8399), (0, 8400, 82, 8399),
		(105, 8399, 223, 8397), (4032, 7369, 4132, 7313), (660, 8374, 685, 8372),
		(2677, 7962, 2756, 7935))
	count = 0
	for x, y, u, v in pairs:
		for sx, sy, adjust in product((-1, 1), (-1, 1), (0, 11)):
			a, b = (sx*x, sy*y, 8000), (sx*u, sy*v, 8000)
			fwd, rev = chord(arm, d, a, b, adjust), chord(arm, d, b, a, adjust)
			require(fwd == [tuple(-p for p in row) for row in reversed(rev)])
			count += 2
	# Six samples with the tie at the third. The mapped cases are
	# beyond the final survey ring, in the four outer corner cells.
	arm.set(SURVEY, survey(lambda x, y: (10 if x >= 0 else -10)+(2 if y >= 0 else -2)))
	for sx, sy, mapped in product((-1, 1), (-1, 1), (False, True)):
		a, b = (sx*5939, sy*5940, 8000), (sx*5940, sy*5939, 8200)
		adjust = 10*sx+2*sy if mapped else 0
		fwd, rev = chord(arm, d, a, b, adjust), chord(arm, d, b, a, adjust)
		require(len(fwd) == 6 and fwd == [tuple(-p for p in row) for row in reversed(rev)])
		count += 2
	# Invalid targets, a tower ceiling between two legal targets and
	# a circular arc beyond the rim must still release no segments.
	for a, b in (((0, 0, 8000), (5940, 5940, 8000)), ((8400, 1, 8000), (0, 0, 8000)),
			((-4800, 3200, 16400), (4800, 3200, 16400))):
		require(not begin(arm, a, b) and next_segment(arm) is None)
	require(shape(arm, (0, 0, 800), (0, 0, 800), (600000, 0, 0, 0)))
	require(not arm.call("path_curve", PATH, DELTA, 0, LINE, SPEC, limit=5000000))
	require(next_segment(arm) is None)
	arm.set(SURVEY, survey(-40))
	require(not begin(arm, (0, 0, 800), (0, 0, 16), survey=SURVEY) and next_segment(arm) is None)
	print("PASS", count, "rim chords, reversed steps, map, bad endpoints, interior ceiling, arc and Z floor")


def transitions(arm):
	d = setup(arm)
	for height in (12, -12):
		arm.set(MAP, survey(height))
		for difference in (-62, -1, 0, 1, 62):
			r = Runtime(arm)
			require(r.call("map", MAP, 0))
			base = 12 if height > 0 else d[-1]-12
			arm.set(POS, pack("<3i", 0, 0, base))
			require(arm.call("locate", RUN+56, DELTA, MACHINE, POS))
			r.line(f"G1 Z{(base*125+difference)/10000:.4f}")
			r.line("G92 Z3")
			original = r.position()
			if height*difference < 0:
				require(not r.submit("M323 S1"))
				r.stopped(POSITION)
				require(r.state()[2] == LIMIT and r.position()[:10] == original[:10])
			else:
				r.line("M323 S1")
				require(r.position()[2] == original[2]-height*125)
				r.line("G1 X0")
				r.line("M323 S0")
				require(r.position() == original)
			require(not any(r.steps))
	# Turning correction off can produce a fractional overshoot too.
	# Do not leave an invalid coordinate that requires a recovery move.
	arm.set(MAP, survey(-10))
	for value in ("0.123", "0.125"):
		r = Runtime(arm)
		require(r.call("map", MAP, 1))
		arm.set(POS, pack("<3i", 0, 0, 10))
		require(arm.call("locate", RUN+56, DELTA, MACHINE, POS))
		r.line("G1 Z"+value)
		if value == "0.123":
			require(not r.submit("M323 S0"))
			r.stopped(POSITION)
			require(r.state()[2] == LIMIT and r.position()[2] == 1230)
		else:
			r.line("M323 S0")
			require(r.position()[2] == 0)
		require(not any(r.steps))
	print("PASS 12 fractional Z transitions including exact limits, unchanged G92 origin and no steps")


def ceilings(arm):
	d = setup(arm)
	total = 0
	for x, y, top in ((7120, 0, 15739), (-7120, 0, 15739), (0, 7120, 15254), (0, -7120, 17143)):
		require(project(d, (x, y, top)) and not project(d, (x, y, top+1)))
		for correction in (-40, 0, 40):
			arm.set(SURVEY, survey(correction))
			start = x, y, top-120-correction
			for extra in (0, 1):
				end = x, y, top+extra-correction
				for p, q in ((start, end), (end, start)):
					require(bool(begin(arm, p, q, survey=SURVEY)) == (extra == 0), p, q, correction)
					if not extra:
						sign = 1 if p == start else -1
						for _ in range(3):
							step = next_segment(arm)
							require(step and step[:3] == (40*sign,)*3, step)
					require(next_segment(arm) is None)
					total += 1
		# Enabling a negative correction raises logical Z without
		# lifting the physical tool. The return must exactly invert it.
		arm.set(MAP, survey(-40))
		r = Runtime(arm)
		require(r.call("map", MAP, 0))
		arm.set(POS, pack("<3i", x, y, top-20))
		require(arm.call("locate", RUN+56, DELTA, MACHINE, POS))
		before = r.position()
		r.line("M323 S1")
		require(r.position()[2] == (top+20)*125)
		r.line("M323 S0")
		require(r.position() == before and not any(r.steps))

	# A correction must never make an out-of-bounds logical point legal.
	for z, adjust in ((-1, 40), (d[-1]+1, -40)):
		arm.set(SURVEY, survey(adjust))
		require(project(d, (0, 0, z+adjust)))
		require(not begin(arm, (0, 0, 8000), (0, 0, z), survey=SURVEY) and next_segment(arm) is None)
	print("PASS", total, "corrected ceiling paths, four stationary toggles and strict logical Z limits")


def rear_switch(arm):
	# A maximum negative correction can put the real rear carriage at
	# its switch while logical Z remains in bounds. A geometric endpoint
	# does not permit the executor to ignore the next switch reading.
	d = setup(arm)
	arm.set(MAP, survey(-160))
	require(project(d, (0, 8400, 15195)) == (24017, 24017, 32322))
	require(project(d, (0, 8400, 15196)) is None)
	r = Runtime(arm)
	require(r.call("map", MAP, 1))
	for line in ("G28", "G1 Z180", "G1 Y105", "G1 Z191.9375"):
		r.line(line)
	require(r.raw() == 4 and r.position()[2] == 1919375)
	steps = r.steps.copy()
	r.line("M323 S0")
	require(r.position()[2] == 1899375)
	r.line("M323 S1")
	require(r.position()[2] == 1919375 and r.steps == steps)
	require(r.submit("G1 Z180") and not r.tick())
	r.stopped(SWITCH)
	require(r.state()[2] == 4 and r.steps == steps)
	print("PASS rear switch still blocks travel at the corrected physical ceiling")


def buffered_switch():
	player = Player(True, revision=14)
	grid = SRAM+0x6400
	for z, reason, ceiling in (("191.9250", 0, False), ("191.9375", SWITCH, True), ("191.9500", POSITION, False)):
		climb = b"G28\nG1 Z180\nG1 Y105\nG1 Z"+z.encode()+b"\n"
		file = climb+b"M323 S0\nM323 S1\nG1 Z180\n"
		player.start(file)
		player.a.set(grid, survey(-160))
		require(player.a.call("exec_map", VIEW+108, grid, 1))
		for _ in range(100):
			player.frames()
			s = player.status()
			if s[0] != RUNNING:
				break
		require(s[0] == (REJECTED if reason else FINISHED) and s[2] == reason and not s[5], z, s)
		require(s[6] == (len(climb) if reason else len(file)) and not s[13] and not s[15], z, s)
		towers = unpack("<3i", player.a.memory(VIEW+56, 12))
		require(towers == ((24017, 24017, 32322) if ceiling else (23062, 23062, 31367)), z, towers)
		if ceiling:
			require(s[12] == 3 and not player.frames(), s)
		elif reason:
			require(s[3] == LIMIT and not s[12], s)
	print("PASS buffered file retreats below the rear switch, stops at contact and rejects one step above")


def run():
	arm = Algorithms("rim", *UNITS, revision=14)
	paths(arm)
	transitions(arm)
	ceilings(arm)
	rear_switch(arm)
	buffered_switch()


if __name__ == "__main__":
	run()
