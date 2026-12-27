"""Check phase reduction, signs, quadrants, atan ratios and error reporting."""
from itertools import product
from math import atan2, cos, isfinite, pi, sin
from random import Random

from machine import require
from thermal_remainder_test import ERRNO, INF, bits, number
from thermal_scale_test import SINGLE, VALUE


def boundaries():
	edges = set(SINGLE)
	for v in (0x397ffffe, 0x39800000, 0x3e8930a4, 0x3f3504f3, 0x3fc90fdb, 0x4f000000, 0x4f490fdb):
		edges.update((v - 1, v, v + 1))
	for quadrant in range(17):
		v = bits(quadrant*pi/4)
		edges.update((v, v+1))
		if v:
			edges.add(v-1)
	return sorted(v | s for v in edges for s in (0, 0x80000000))


def simulated_slow_path(pair):
	# Force the otherwise incompatible zero test after the large-product
	# branch. Separately inject an exact right-angle reduction.
	def large(m, a, b, *_):
		require(a == 0x3f22f983 and (b & 0x7fffffff) == 0)
		m.events.append(("large", a, b))
		return INF

	def right_angle(m, address, *_):
		require(m.read(address) == 0x50000000)
		m.events.append(("reduced", m.read(address)))
		m.write(address, 0)
		return 0

	for entry, handler, word in (("float_multiply", large, 0), ("reduce_angle_single", right_angle, 0x50000000)):
		with pair.intercept(entry):
			pair.mock(entry, handler)
			for m in pair.machines:
				m.cpu.ctl_flush_tb()
			for phase, expected in enumerate((0, 0x3f800000, 0x80000000, 0xbf800000)):
				require(pair.call("sine_phase_single", word, phase, results=1) == expected)
				require(len(pair.original.events) == 1)
		for m in pair.machines:
			m.cpu.ctl_flush_tb()


def verify(pair):
	rng = Random(0x38bd8)
	pair.reset()
	simulated_slow_path(pair)
	edges = boundaries()
	for x, flags in product(edges, range(16)):
		pair.call("atan_kernel", x, flags, results=1)
	samples = [i | s for i in SINGLE for s in (0, 0x80000000)]
	for y, x in product(samples, repeat=2):
		pair.call("atan2_single", y, x, results=1)
	for i in range(1024):
		x, y = rng.getrandbits(32), rng.getrandbits(32)
		pair.call("atan2_single", y, x, results=1)
		x, y = bits(rng.uniform(-100, 100)), bits(rng.uniform(-100, 100))
		angle = pair.call("atan2_single", y, x, results=1)
		require(abs(number(angle) - atan2(number(y), number(x))) < 1e-6)
	for i, word in enumerate(edges + [rng.getrandbits(32) for _ in range(768)]):
		pair.write(VALUE, word)
		quadrant = pair.call("reduce_angle_single", VALUE, results=1)
		require(quadrant < 4)
		for phase in (0, 1, 2, 3) if i < len(edges) else (i & 3,):
			pair.write(ERRNO, 0x67676767)
			result = pair.call("sine_phase_single", word, phase, results=1)
			magnitude = word & 0x7fffffff
			require(pair.original.read(ERRNO) == (33 if magnitude == INF else 0x67676767))
			if magnitude > INF:
				require(result == word)
			elif magnitude == INF:
				require(result == 0x7fffffff)
			elif isfinite(number(word)) and abs(number(word)) <= 2*pi:
				expected = (cos if phase & 1 else sin)(number(word))
				require(abs(number(result) - (-expected if phase & 2 else expected)) < 1e-6)
