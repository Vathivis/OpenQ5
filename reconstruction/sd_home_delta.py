"""Compare both approaches, all switch outcomes and the final tower correction."""
from contextlib import contextmanager
from itertools import product, permutations
from random import Random
from struct import pack, unpack

import unicorn as uc
from unicorn import arm_const as arm

from machine import require
from sd_position import CONFIG, FIRST, floating
from sd_scan import BUFFERED, output, text
from settings import MIRROR

MOTION, DERIVED = 0x20001f18, 0x2000a5a4
FLAGS, STATE, HOME = MOTION+0x10c, MOTION+0x10d, MOTION+0x10e
PLANNED, TOWERS, LIMITS = MOTION+0x8c, MOTION+0xc8, MOTION+0xfc
STABLE, LATCHED, ENABLE = MOTION+0x1e8, MOTION+0x1f0, DERIVED+9
TOOL, LEFT = 0x20001748, MOTION+0x168
ALL = b"\1\1\1"
CALLS = ("probe_move", "select_extruder", "buffer_write", "serial_byte")


def signed(value):
	return value if value < 1 << 31 else value-(1 << 32)


def arguments(m, *args):
	sp = m.cpu.reg_read(arm.UC_ARM_REG_SP)
	return (*map(signed, args), *unpack("<4I", m.cpu.mem_read(sp, 16)))


def triple(m, address):
	return unpack("<3i", m.cpu.mem_read(address, 12))


def moves(m):
	return [e for e in m.events if e[0] == "move"]


def fixture(pair, single=0, buffered=0, clearance=1.5, direction=1):
	pair.reset()
	pair.write(FLAGS, bytes([single << 7, 0x45, 0x93]))
	pair.write(BUFFERED, buffered, 1)
	pair.write(TOOL, FIRST)
	pair.write(FIRST, 1, 1)
	pair.write(CONFIG+0x7e, direction & 255, 1)
	pair.write(CONFIG+4, 3, 1)
	pair.write(ENABLE, ALL)
	pair.write(DERIVED+0x7e, 1, 1)
	pair.write(DERIVED+0x88, floating(2))
	pair.write(DERIVED+0x94, floating(clearance))
	pair.write(MIRROR+0x371, floating(200))
	pair.write(MIRROR+0x37d, pack("<3h", 1, -3, 11))
	pair.write(0x20002050, pack("<3f" if single else "<3I", *([100000000]*3)))
	pair.write(0x20002064, pack("<7i", 0, 6000, 0, -6000, 0, 0, 8000))
	pair.write(MOTION+0x2c, pack("<4f", 80, 80, 80, 90))
	pair.write(MOTION+0x3c, pack("<4f", 1/80, 1/80, 1/80, 1/90))
	pair.write(MOTION+0xbc, pack("<3f", 30, 45, 60))
	pair.write(MOTION+0x12c, floating(2.5))
	pair.write(MOTION+0x134, 20000)
	pair.write(MOTION+0x17c, pack("<6i", 16000, 16000, 16000, 0, 0, 0))
	pair.write(MOTION+0x1c0, pack("<3f", -1, 1, 3))
	pair.write(PLANNED, pack("<4i", 300, 240, 450, 15))
	pair.write(LATCHED, 0x1234)
	output(pair)
	return pair.original


def services(pair, release=0, final=0, enables=None):
	def move(m, *args):
		x, y, z, e, feed, wait, check, optimize = arguments(m, *args)
		require(x == y == e == 0 and wait == optimize == 1)
		i = len(moves(m))
		if i in (0, 2) and check:
			require(m.read(HOME, 1) & 64 and not m.read(LATCHED))
			require(triple(m, LEFT) == (-1, -1, -1) and triple(m, PLANNED) == (0, 0, 0))
		m.events.append(("move", z, feed, check, triple(m, PLANNED), triple(m, TOWERS)))
		if check:
			m.write(STABLE, (0, release, 0, final)[i])
			if enables:
				m.write(ENABLE, enables[i])
		m.write(LEFT, 701+i)
		m.write(PLANNED+8, 32000+i)
		m.write(TOWERS, pack("<3i", 7, 8, 9))

	def select(m, tool, *_):
		require(tool == m.read(m.read(TOOL), 1))
		m.events.append(("select", tool, triple(m, PLANNED), triple(m, TOWERS)))

	pair.mock("probe_move", move)
	pair.mock("select_extruder", select)


@contextmanager
def observe(pair, contacts=None):
	# A change between the stock write of 0xaa and the next switch read
	# models the interrupt updating the debounced inputs.
	def sample(cpu, access, addr, size, value, m):
		i = len(moves(m))
		if i in (1, 3):
			m.write(STABLE, contacts[i//2])

	hooks = []
	try:
		for m in pair.machines:
			hooks.append((m, m.trace_writes(MOTION+0x8c, 0x168)))
			if contacts is not None:
				hooks.append((m, m.cpu.hook_add(uc.UC_HOOK_MEM_READ, sample, m, STABLE, STABLE)))
		yield
	finally:
		for m, h in hooks:
			m.cpu.hook_del(h)


def switches(pair):
	for mode, buffered, clear, direction in product((0, 1), (0, 1), (-1, 0, 1.5), (-1, 1)):
		for stage, mask in product(range(4), (0, 2, 8, 32, 42, 0xff)):
			m = fixture(pair, mode, buffered, clear, direction)
			mask &= 42
			states = [42, 0, 42, 0]
			states[stage] = mask
			services(pair, states[1], states[3])
			with observe(pair, states[::2]):
				pair.call("home_delta")
			expected = [(48000, 60, 1)]
			ok = states[0] == 42
			if ok:
				expected.append((-160, 20, 1))
				ok = not states[1]
			if ok:
				expected.append((48000, 20, 1))
				ok = states[2] == 42
			if ok and clear > 0:
				expected.append((-120*direction, 60, 1))
				ok = not states[3]
			expected.append((-11, 60, 0))
			log = moves(m)
			require([e[1:4] for e in log] == [(steps, floating(feed), check) for steps, feed, check in expected])
			require(log[-1][5] == (23990, 23986, 22000))
			require(m.read(STATE, 1) == 0x44+ok and m.read(HOME, 1) == 0x93)
			require(text(m) == (b"" if ok else b"RequestPause:Homing failed!"+(b"\n" if buffered else b"\r\n")))
			require(m.events[-1] == ("select", 1, (0, 0, 15800), (23800, 23800, 21800)))
			require(triple(m, LIMITS) == triple(m, TOWERS))
			require(m.read(MOTION+0x134) == 20000+int(max(clear, 0)*80))


def enabled(pair):
	for stage, flags in product(range(4), product((0, 1, 2), repeat=3)):
		m = fixture(pair)
		sequence = [ALL]*4
		sequence[stage] = bytes(flags)
		services(pair, enables=sequence)
		pair.call("home_delta")
		failed = stage in (0, 2) and sequence[stage] != ALL
		require(bool(text(m)) == failed and moves(m)[-1][3] == 0)


def corrections(pair, rng):
	for trim in (*permutations((-32768, 0, 32767)), (0, 0, 0), (12, 12, 11)):
		m = fixture(pair)
		services(pair)
		pair.write(MIRROR+0x37d, pack("<3h", *trim))
		pair.call("home_delta")
		require(moves(m)[-1][1] == -max(trim))
	for i in range(256):
		m = fixture(pair, i & 1, i & 2)
		services(pair)
		pair.write(MOTION+0x188, rng.randbytes(12))
		pair.write(MIRROR+0x37d, rng.randbytes(6))
		pair.write(MOTION+0xc4, rng.getrandbits(32))
		pair.write(MOTION+0x34, floating(rng.uniform(1, 500)))
		pair.write(DERIVED+0x88, rng.getrandbits(32))
		pair.write(DERIVED+0x94, rng.getrandbits(32))
		pair.write(CONFIG+0x7e, rng.randrange(256), 1)
		pair.write(MIRROR+0x371, rng.getrandbits(32))
		pair.call("home_delta")
		require(triple(m, LIMITS) == triple(m, TOWERS))


def verify(pair):
	with pair.intercept(*CALLS):
		switches(pair)
		enabled(pair)
		corrections(pair, Random(0x1704c))
