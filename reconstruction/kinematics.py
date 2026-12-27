"""Check all tower failure branches, the correction cache, roots and trapezoid planning."""
from itertools import product
from random import Random
from struct import pack, unpack

from bed import FLAGS, MOTION, setup
from configuration import CONFIG, DERIVED
from settings import MIRROR
from machine import require
import reports
from leveling import TOWERS, ROD_SQUARED

CACHE = 0x20002878
INPUT = 0x20000200
OUTPUT = INPUT + 12


def numbers(pair, rng):
	pair.reset()
	require(pair.call("error_location", results=1) == 0x200028b0)
	pair.call("math_domain_error")
	require(pair.original.read(0x200028b0) == 33)
	for width in (32, 64):
		fraction = 23 if width == 32 else 52
		one = (127 if width == 32 else 1023) << fraction
		sign = 1 << (width-1)
		infinity = sign - (1 << fraction)
		edges = (0, 1, (1 << fraction)-1, 1 << fraction, one-1, one, one+1, 3*one//2,
			infinity-1, infinity, infinity+1, infinity+(1 << (fraction-1)))
		values = [n | flag for n, flag in product(edges, (0, sign))]
		values.extend(rng.getrandbits(width) for _ in range(160))
		for bits in values:
			pair.write(0x200028b0, 0)
			if width == 32:
				pair.call("sqrt_single", bits, results=1)
			else:
				words = (bits & 0xffffffff, bits >> 32)
				pair.call("sqrt_double", *words, results=2)
				pair.call("double_to_int", *words, results=1)
				pair.call("floor_double", *words, results=2)


def ramps(pair, rng):
	move = 0x20000400
	# The command fixture starts without any acceleration settings. Check
	# the two encodings that produce a zero divisor in the original code.
	for value in (0, 0x80000000):
		pair.write(move, bytes(408))
		pair.write(move+0x180, value)
		pair.write(move+0x188, 20)
		pair.write(move+0x194, 900)
		pair.call("plan_ramps", move)
		require(pair.original.read(move+0x17c) == 401*0x10001)
	for i in range(400):
		pair.write(move, rng.randbytes(416))
		pair.write(move, pack("<II", int(i == 0), int(i == 1)))
		pair.write(move+0x4c, pack("<f", 0.125 if i % 2 else 1))
		edges = (0.0, 0.125, 0.5, 1.0, 1.5, 8.0)
		pair.write(move+0x58, pack("<2f", rng.choice(edges), rng.choice(edges)))
		peak = rng.choice((0, 1, 1200, 65535, 100000, 170000))
		accel = rng.choice((1, 444, 80000, 0x7fffffff))
		pair.write(move+0x180, accel)
		pair.write(move+0x188, peak)
		pair.write(move+0x194, rng.choice((1, 20, 200, 4096, 32767, 262144)))
		pair.call("plan_ramps", move)
		require(i == 1 or pair.original.read(move) & 1)
		# A second pass must preserve the already calculated fields.
		pair.call("plan_ramps", move)


def move(pair, x, y, z):
	pair.write(INPUT, pack("<3i", x, y, z))
	pair.write(OUTPUT, bytes([0xab])*12)
	return pair.call("delta_towers", INPUT, OUTPUT, results=1)


def towers(pair, rng):
	for single in (False, True):
		setup(pair, rng)
		pair.write(CACHE, bytes(12))
		pair.write(0x20002064, pack("<7i", 1200, *TOWERS))
		pair.write(FLAGS, single << 7, 1)
		kind = "<3f" if single else "<3I"
		pair.write(0x20002050, pack(kind, *(ROD_SQUARED + n for n in (0, -34399, 34401))))
		accepted = 0
		for i in range(1200):
			z = (16, -7100, 300, 900, 0)[(i//37) % 5]
			age, old_z, _ = unpack("<3i", pair.original.cpu.mem_read(CACHE, 12))
			accepted += move(pair, rng.randrange(-9700, 9701), rng.randrange(-9700, 9701), z)
			require(pair.original.read(CACHE) == (0 if age >= 14 or old_z != z else age + 1))
		require(0 < accepted < 1200)
		# Split out failures by axis and tower. The original leaves earlier
		# tower results in place on failure and reports only in double mode.
		pair.write(MOTION+40, 0, 1)
		pair.write(CACHE, bytes(12))
		pair.write(0x20002050, pack(kind, *([ROD_SQUARED]*3)))
		for i, axis in enumerate("ABC"):
			for dx, dy, reason in ((0, 65535, "pos y steps "), (0, 65534, "pos y square "),
					(-65535, 0, "pos x steps "), (65534, 0, "pos x square "), (0, 17200, " hit floor")):
				positions = [0]*6
				positions[2*i:2*i+2] = [dx, dy]
				pair.write(0x20002068, pack("<6i", *positions))
				pair.write(FLAGS, single << 7, 1)
				require(not move(pair, 0, 0, 3))
				expected = b"" if single else ("Error:" + axis + reason + "\n").encode()
				require(reports.output(pair.original) == expected, reports.output(pair.original), expected)
				pair.write(FLAGS, (single << 7) | 64, 1)
				require(move(pair, 0, 0, 3) == (reason == " hit floor"))


def geometry(pair, rng):
	setup(pair, rng)
	pair.write(CACHE, bytes(12))
	for k, mode in enumerate((0, 3, 4, 5, *([3]*240))):
		pair.write(CONFIG+4, mode, 1)
		pair.write(CONFIG+0x158, rng.randint(55, 92))
		pair.write(DERIVED+0x7e, int(mode >= 3), 1)
		pair.write(DERIVED+0x64, pack("<f", 15))
		pair.write(FLAGS, (k & 1)*128 | 2, 1)
		pair.write(MOTION+0x28, k % 2, 1)
		pair.write(MOTION+0x14c, 0)
		scale = rng.choice((80, 80.125, 160, 320, 400))
		pair.write(MOTION+0x2c, pack("<4f", 77, 89, scale, 367))
		pair.write(MOTION+0x4c, pack("<8f", *(rng.randint(100, 8000) for _ in range(8))))
		pair.write(MOTION+0x194, pack("<6f", 200, -100, 205, -102.5, 210, 0.125))
		pair.write(MOTION+0x148, pack("<f", rng.uniform(95, 110)))
		pair.write(MIRROR+0x379, pack("<hh", rng.choice((-1, 0, 12, 15, 70, 180)), rng.randint(-10, 160)))
		pair.write(MIRROR+0x371, pack("<f", 215))
		angles = [degree + rng.uniform(-5, 5) for degree in (210, 330, 90)]
		pair.write(MIRROR+0x385, pack("<7f", *angles, *(rng.uniform(-1, 1) for _ in range(3)), 105))
		pair.write(MIRROR+0x3a5, pack("<3f", *(rng.uniform(-1, 1) for _ in range(3))))
		pair.call("update_kinematics", limit=600000)
		require(not pair.original.read(FLAGS, 1) & 2)
		if mode == 3:
			require(bool(pair.original.read(FLAGS, 1) & 128) == (scale >= 320))
		if mode >= 3:
			require(pair.original.read(MOTION+0x118, 2) >= 15)
	# The radius and the first rod select the storage format separately.
	# Keep all three rods above the tower radius for the center transform.
	pair.write(MOTION+0x34, pack("<f", 256))
	pair.write(MIRROR+0x391, bytes(12))
	pair.write(MIRROR+0x3a5, bytes(12))
	for rod, diameter in product((65533, 65534, 65535, 65536), (62000, 65534, 65535, 65536)):
		pair.write(MIRROR+0x371, pack("<f", rod/256))
		pair.write(MOTION+0x148, pack("<f", diameter/512))
		pair.call("update_kinematics", limit=600000)
		require(bool(pair.original.read(FLAGS, 1) & 128) == (max(rod, diameter) >= 65535))
		require(all(pair.original.read(MOTION+0x188+4*i) == 0 for i in range(3)))


def verify(pair):
	with pair.intercept("buffer_write"):
		verify_calls(pair)


def verify_calls(pair):
	rng = Random(0x1e580)
	numbers(pair, rng)
	ramps(pair, rng)
	towers(pair, rng)
	geometry(pair, rng)
