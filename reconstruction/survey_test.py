"""Check G33 point order, extrapolation, partial writes and saved correction state."""
from itertools import product
from random import Random
from struct import pack, unpack

from machine import require
from bed import CELLS, MOTION, FLAGS, MODE, setup
from kinematics import CONFIG, DERIVED, MIRROR
from thermal_targets_test import bits
import reports

SERVICES = ("probe_start", "probe_measure", "probe_end", "delta_queue", "survey_move",
	"settings_store", "nv_write", "nv_read", "buffer_write")
CORNERS = (0, 20, 4, 24)
OTHER = 0x20000600


def run(pair, rng, delta, fail, variant, entry):
	setup(pair, rng)
	reports.configure(pair, bool(variant & 1))
	grid = MOTION if entry or variant % 3 else OTHER
	pair.write(MODE, 3 if delta else 0, 1)
	pair.write(DERIVED+0x7e, int(delta), 1)
	pair.write(CONFIG+0x7e, 255 if variant & 2 else 1, 1)
	pair.write(MIRROR+0x328, bits(18 if variant & 1 else -3))
	pair.write(MIRROR+0x348, bits(110))
	pair.write(MIRROR+0x3dc, bytes([int(variant & 4 != 0), 0x55]))
	pair.write(MOTION+0x12c, bits(-1.25))
	pair.write(MOTION+0x2c, pack("<8f", 80, 90, 64, 367, 1/80, 1/90, 1/64, 1/367))
	pair.write(MOTION+0x1c0, bytes(12))
	pair.write(0x20001cd4, 0)
	pair.write(grid, pack("<2I8iB", 0, 0, 3440, 6880, 3200, -6400, 3600, -7200, 80, 800, 1))
	pair.write(FLAGS, (variant & 1)*32, 1)
	pair.write(CELLS, pack("<25i", *([1000]*25)))
	indices = [5*y+x for y in range(4, -1, -1) for x in range(5) if not delta or 5*y+x not in CORNERS]
	heights = [rng.randrange(-80, 81) for _ in range(25)]
	z = 23 if variant & 1 else 5

	def start(m, enable, *_):
		require(enable == 1 and not m.read(grid+0x28, 1))
		m.events.append(("start",))

	def enqueue(m, check, optimize, *args):
		require(check == 0 and optimize == 1 and (not delta or args[0] == 1))
		i = indices[sum(e[0] == "queue" for e in m.events)]
		col, row = i % 5, i // 5
		x = (3440*col-6880 if delta else 3200*col-6400)/80
		y = (3440*row-6880 if delta else 3600*row-7200)/90
		m.events.append(("queue", i, bytes(m.cpu.mem_read(MOTION+0x9c, 12))))
		require(m.read(MOTION+0xd8) == bits(x) and m.read(MOTION+0xe0) == bits(z))
		require(abs(unpack("<f", m.cpu.mem_read(MOTION+0xdc, 4))[0]-y) < 0.00001)
		return int(not (variant == 7 and i == 12))

	def measure(m, *args):
		require(args == (0, 0, 1, 1))
		n = sum(e[0] == "sample" for e in m.events)
		m.events.append(("sample", n))
		return bits(-888 if n == fail else z-heights[indices[n]]/64)

	def save(m, reset, *_):
		require(reset == 0 and not m.read(grid+0x28, 1))
		m.events.append(("save",))

	pair.mock("probe_start", start)
	pair.mock("probe_end", lambda m, *_: m.events.append(("end",)))
	pair.mock("probe_measure", measure)
	pair.mock("settings_store", save)
	pair.mock("delta_queue" if delta else "survey_move", enqueue)
	if entry:
		ok = pair.call("survey_entry", results=1, limit=2000000)
	else:
		ok = pair.call("survey", grid, results=1, limit=2000000)
	m = pair.original
	require(ok == (fail < 0) and m.read(grid+0x28, 1) == ok)
	output = reports.output(m)
	require(output.startswith(b"Z correction disabled"))
	require(m.events.count(("start",)) == m.events.count(("end",)) == 1)
	require(m.events.count(("save",)) == ok)
	written = [(e[1]-0x546)//4 for e in m.events if e[0] == "store" and 0x546 <= e[1] < 0x5aa]
	want = indices if ok else indices[:fail]
	values = [1000]*25
	for i in want:
		values[i] = heights[i] - (80 if variant & 2 else 0)
	if ok and delta:
		want += list(CORNERS)
		for i, a, b, c, d in ((0, 1, 5, 2, 10), (20, 21, 15, 22, 10),
				(4, 3, 9, 2, 14), (24, 23, 19, 22, 14)):
			values[i] = int(values[a]+values[b]-(values[c]+values[d])/2)
	require(written == want and m.cpu.mem_read(CELLS, 100) == pack("<25i", *values))
	if ok:
		require(output.count(b"G33 X") == 25 and b"Z correction enabled" in output)
		require(m.read(MIRROR+0x3dc, 2) == (0x5501 if variant & 4 else 1))
		require((b"returns error" in output) == (delta and variant == 7))
	else:
		require(b"Stopping distortion" in output and b"Z correction enabled" not in output)


def verify(pair):
	rng = Random(0x19cd4)
	with pair.intercept(*SERVICES):
		for delta, variant, entry in product((False, True), range(8), (False, True)):
			run(pair, rng, delta, -1, variant, entry)
		for delta in (False, True):
			for n in range(21 if delta else 25):
				run(pair, rng, delta, n, n % 8, n & 1)
