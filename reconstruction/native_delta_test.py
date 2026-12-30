# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Compare the native ARM delta transform to a separate geometric model."""
from argparse import ArgumentParser
from math import cos, floor, isqrt, radians, sin
from random import Random
from struct import pack, unpack

from machine import SRAM, require
from native_model import Algorithms
from native_survey_test import point

MACHINE, DELTA, POS, TOWER = (SRAM+i for i in (0x400, 0x500, 0x600, 0x640))
# Named fields observed on one Q5. No EEPROM data file or image is needed.
Q5 = dict(steps=(80000, 80000, 80000, 367000), length=(105000, 105000, 218529),
	probe=(0, 0, 18500), rod=214100, radius=106900, printable=105000, home=(30000,)*3,
	lift=0, angle=(210000, 330000, 90000), radial=(0, 0, 0), adjust=(0, 0, 0),
	offset=(26, 18, 0), drive=3, invert=(0, 0, 0, 1), enable=(0,)*4,
	direction=(1, 1, 1), dual=(0, 0, 0))


def machine(m):
	return pack("<29i18B2x", *m["steps"], *m["length"], *m["probe"], m["rod"],
		m["radius"], m["printable"], *m["home"], m["lift"], *m["angle"],
		*m["radial"], *m["adjust"], *m["offset"], m["drive"], 1, 1, 0,
		*m["invert"], *m["enable"], *m["direction"], *m["dual"])


def geometry(m):
	h = m["length"][2]*80//1000-m["lift"]*80//1000
	def component(f, i):
		r = (m["radius"]+m["radial"][i])*80/1000
		return floor(r*f(radians(m["angle"][i]/1000))+.5+1e-10)
	x, y = ([component(f, i) for i in range(3)] for f in (cos, sin))
	rod2 = [((m["rod"]+a)*80//1000)**2 for a in m["adjust"]]
	top = [h+isqrt(r-a*a-b*b) for r, a, b in zip(rod2, x, y)]
	return *x, *y, *rod2, *top, *m["offset"], m["printable"]*80//1000, h


def project(d, p):
	x, y, z = p
	if x*x+y*y > d[-2]**2 or not 0 <= z <= d[-1]:
		return
	heights = []
	for i in range(3):
		s = d[i+6]-(x-d[i])**2-(y-d[i+3])**2
		if s <= 0 or not 1200 <= z+isqrt(s) <= d[i+9]:
			return
		heights.append(z+isqrt(s))
	return tuple(heights)


def setup(arm, m=Q5):
	arm.set(MACHINE, machine(m))
	require(arm.call("delta_setup", DELTA, MACHINE))
	expected = geometry(m)
	actual = unpack("<17i", arm.memory(DELTA, 68))
	require(actual == expected, "geometry", m, actual, expected)
	return expected


def lift_cases():
	# Stock sets the maximum before it subtracts the lift. The two
	# truncations do not commute. Model the reported values as exact
	# thousandths and only then round the final coordinate down.
	from fractions import Fraction
	arm = Algorithms("delta-home", "delta", revision=13)
	n = 0
	for length in (10000, 10012, 218529, 230000):
		for lift in (*range(126), 1250, length-13, length-1):
			m = dict(Q5, length=(*Q5["length"][:2], length), lift=lift)
			arm.set(MACHINE, machine(m))
			height = floor(floor(Fraction(length*80, 1000))-Fraction(lift*80, 1000))
			ok = arm.call("delta_setup", DELTA, MACHINE)
			require(bool(ok) == (height > 0), length, lift, height)
			require(unpack("<17i", arm.memory(DELTA, 68))[-1] == max(0, height), length, lift)
			n += 1
	print(f"PASS {n} DEV-13 height and fractional lift cases")


def run():
	lift_cases()
	arm = Algorithms("delta", "delta")
	rng = Random(0x05103)
	roots = {0, 1, 2, 3, 4, 0xffffffff}
	for n in range(1, 65536, 197):
		roots.update((n*n-1, n*n, n*n+1))
	for n in roots:
		require(arm.call("isqrt", n) == isqrt(n), n)

	tests = rejected = 0
	def check(d, p):
		nonlocal tests, rejected
		tests += 1
		arm.set(POS, pack("<3i", *p))
		arm.set(TOWER, b"\x7e"*12)
		ok = arm.call("delta_at", DELTA, POS, TOWER)
		expected = project(d, p)
		if expected is None:
			rejected += 1
			require(not ok and arm.memory(TOWER, 12) == b"\x7e"*12, "invalid target", p)
		else:
			got = unpack("<3i", arm.memory(TOWER, 12))
			require(ok and got == expected, "target", p, got, expected)
		return ok

	d = setup(arm)
	top = d[-1]
	require(top == 17482 and d[-5:-2] == (26, 18, 0))
	require(check(d, (0, 0, top)) and check(d, (0, 0, 0)))
	for p in ((0, 0, -1), (0, 0, top+1), (0, 8400, top), (8400, 1, 0)):
		require(not check(d, p))
	for i in range(3):
		for n in (-2**31, 2**31-1):
			p = [0]*3
			p[i] = n
			require(not check(d, p))
	# Cover every survey target, including the 89 mm ring, at the
	# saved probe height. No output mode or movement is involved.
	nodes = 0
	for n in range(5, 14):
		for rim in (0, 89):
			for i in range(n*n):
				x, y, _ = point(n, rim, i)
				require(check(d, (x, y, 1480)))
				nodes += 1
	for _ in range(128):
		m = dict(Q5, angle=tuple(a+rng.randint(-2000, 2000) for a in Q5["angle"]),
			radial=tuple(rng.randint(-750, 750) for _ in range(3)),
			adjust=tuple(rng.randint(-750, 750) for _ in range(3)),
			lift=rng.randint(0, 5000))
		d = setup(arm, m)
		for _ in range(32):
			check(d, (rng.randint(-8500, 8500), rng.randint(-8500, 8500), rng.randint(-10, top)))
	# A shorter rod makes the far side unreachable. Squaring a negative
	# residual or letting one tower move on its own would be incorrect.
	d = setup(arm, dict(Q5, rod=200000))
	require(not check(d, (0, -8200, 0)))
	bad = [dict(steps=(80000, 80000, 40000, 367000)), dict(drive=0), dict(lift=-1),
		dict(lift=218529), dict(printable=105001), dict(printable=0), dict(radius=0),
		dict(rod=106901), dict(offset=(26, 18, 1)), dict(offset=(-1, 0, 1)),
		dict(offset=(0, 0, 801)), dict(adjust=(2**31-1, 0, 0)),
		dict(radial=(0, -2**31, 0)), dict(angle=(210000, 90000, 90000)),
		dict(length=(0, 0, 2**31-1)), dict(length=(0, 0, 0))]
	for fields in bad:
		setup(arm)
		arm.set(MACHINE, machine(dict(Q5, **fields)))
		require(not arm.call("delta_setup", DELTA, MACHINE), "bad settings", fields)
		arm.set(POS, bytes(12))
		require(not arm.call("delta_at", DELTA, POS, TOWER), "stale geometry", fields)
	print(f"PASS {len(roots)} roots, {tests} targets ({nodes} survey nodes, {rejected} rejected), "
		f"128 adjusted profiles, {len(bad)} invalid profiles")


def compare():
	"""Compare to the separately linked reconstruction, without a vendor image."""
	import build
	from bed import FLAGS, MOTION
	from configuration import CONFIG, DERIVED
	from machine import Machine
	from settings import MIRROR

	_, sections, names = build.read_link(build.OUT/"compare.elf")
	recovered = Machine(sections, {})
	arm = Algorithms("delta-reference", "delta")
	d = setup(arm)
	write = recovered.cpu.mem_write
	def call(name, *args):
		result, = recovered.run(names["q5_"+name], args, [0]*13, 1, 600000, 1)
		require(not recovered.events)
		return result
	write(CONFIG+4, bytes([3]))
	write(DERIVED+0x7e, bytes([1]))
	write(DERIVED+0x64, pack("<f", 15))
	write(FLAGS, bytes([0]))
	write(MOTION+0x2c, pack("<4f", 80, 80, 80, 367))
	write(MOTION+0x4c, pack("<8f", *([1000]*8)))
	write(MOTION+0x194, pack("<6f", 105, 0, 105, 0, Q5["length"][2]/1000, 0))
	write(MOTION+0x148, pack("<f", Q5["radius"]/1000))
	write(MIRROR+0x371, pack("<f", Q5["rod"]/1000))
	write(MIRROR+0x385, pack("<7f", 210, 330, 90, 0, 0, 0, 105))
	call("update_kinematics")
	require(unpack("<6i", recovered.cpu.mem_read(0x20002068, 24)) ==
		(d[0], d[3], d[1], d[4], d[2], d[5]))
	require(unpack("<3i", recovered.cpu.mem_read(0x20002050, 12)) == d[6:9])
	xyz = SRAM+0x200
	cases = [(0, 0, 0), (0, 0, d[-1])]
	for n in range(5, 14):
		for rim in (0, 89):
			cases.extend((*point(n, rim, i)[:2], 1480) for i in range(n*n))
	for p in cases:
		data = pack("<3i", *p)
		arm.set(POS, data)
		write(xyz, data)
		require(call("delta_towers", xyz, xyz+12) == arm.call("delta_at", DELTA, POS, TOWER) == 1, p)
		require(arm.memory(TOWER, 12) == recovered.cpu.mem_read(xyz+12, 12), "different towers", p)
	print(f"PASS native and reconstructed ARM agree on {len(cases)} Q5 tower triples")


if __name__ == "__main__":
	parser = ArgumentParser(description=__doc__, allow_abbrev=False)
	parser.add_argument("--compare", action="store_true", help="Also check the existing reconstruction/compare.elf")
	options = parser.parse_args()
	run()
	if options.compare:
		compare()
