"""Check fan propagation, case light responses, and the two retraction sequences."""
from itertools import product
from random import Random
from struct import pack, unpack

from unicorn import arm_const as arm

from machine import require
import reports
from thermal_control_test import DERIVED, DUTY, TOOLS
from thermal_epr_test import MIRROR

REQUEST = 0x2000202a
MODE = 0x20002029
MOVES = 0x20000ce0
FEED = 0x200020c4
FLOW = 0x20002040
E_STEPS = 0x20001fb0
Z_STEPS = 0x20001f4c
Z_SPEED = 0x20001fcc
Z_OFFSET = 0x20002010


def bits(x):
	return unpack("<I", pack("<f", x))[0]


def outputs(pair):
	for buffered in (False, True):
		pair.reset()
		reports.configure(pair, buffered)
		pair.write(DERIVED+0x31, 3, 1)
		for state in (0, 1, 2, -1):
			pair.call("set_case_light", state)
			require(not pair.original.events)
		pair.call("report_case_light")
		require(b"No case lights" in reports.output(pair.original))
		for pending, immediate, mode, old, speed in product((0, 1), (0, 1), (0, 1), (0, 23, 255),
				(-0x80000000, -1, 0, 1, 23, 84, 85, 254, 255, 256, 0x7fffffff)):
			pair.write(MOVES, pending)
			pair.write(MODE, mode, 1)
			pair.write(REQUEST, old, 1)
			pair.write(DUTY+3, old, 1)
			pair.write(0x2000a22a, 0, 1)
			for i in range(8):
				pair.write(0x20000008 + i*0x198, 16+i, 1)
			pair.call("set_fan", speed, immediate)
			m = pair.original
			clamped = max(0, min(255, speed))
			propagate = speed != old and (not pending or immediate)
			require(m.read(REQUEST, 1) == clamped)
			require(m.read(DUTY+3, 1) == (clamped if propagate else old))
			for i in range(8):
				require(m.read(0x20000008+i*0x198, 1) == (clamped if propagate and not mode else 16+i))
			require(bool(reports.output(m)) == (old != speed))
			if propagate and old < clamped < 85:
				require(m.read(0x2000a22a, 1) == (2 if old else 8))


def install(pair, tool):
	pair.reset()
	pair.write(FEED, bits(97.25))
	pair.write(FLOW, bits(1.0))
	pair.write(E_STEPS, 0x12345678)
	pair.write(Z_STEPS, bits(400))
	pair.write(Z_SPEED, bits(13.875))
	pair.write(Z_OFFSET, bits(0.25))
	pair.write(tool+0x10, bits(93.5))
	pair.write(MIRROR+992, pack("<7f", 3, 5, 65, 0.5, 0.25, 0.125, 31))

	def move(name, count):
		def record(m, x, y, z, e):
			sp = m.cpu.reg_read(arm.UC_ARM_REG_SP)
			stack = unpack(f"<{count}I", m.cpu.mem_read(sp, 4*count))
			m.events.append((name, x, y, z, e, *stack, m.read(FEED), m.read(E_STEPS),
				m.read(Z_OFFSET), m.read(tool+0x98, 1)))
			# Model changed motion state. Check which values the caller restores.
			m.write(FEED, bits(10 if name == "move-e" else 20))
			m.write(E_STEPS, 0x12340000 if name == "move-e" else 0x1234aaaa)
			m.write(Z_OFFSET, bits(2 if name == "move-e" else 3))
		return record

	pair.mock("probe_move", move("move-e", 4))
	pair.mock("relative_move", move("move-z", 3))


def retract(pair):
	for tool, switch, lift in product((TOOLS, TOOLS+0x9c), (0, 1), (0, 0.001, 0.0025, 0.25, -5)):
		install(pair, tool)
		pair.write(MIRROR+1004, bits(lift))
		pair.write(tool+0x98, 0xa2, 1)
		z = int(lift*400)
		for requested in (1, 1, 0, 0):
			m = pair.original
			change = requested != (m.read(tool+0x98, 1) & 1)
			pair.call("firmware_retract", tool, requested, switch)
			require(m.read(FEED) == bits(97.25))
			require(m.read(tool+0x98, 1) == 0xa2 | requested)
			if not change:
				require(not m.events)
				continue
			order = ["move-e"] + (["move-z"] if z > 0 else [])
			require([e[0] for e in m.events] == (order if requested else order[::-1]))
			move = next(e for e in m.events if e[0] == "move-e")
			length = (5 if switch else 3) + (0 if requested else (0.125 if switch else 0.25))
			count = int(93.5*length)*(-1 if requested else 1)
			require(move[1:9] == (0, 0, 0, count & 0xffffffff, bits(65 if requested else 31), 0, 0, 1))
			if z > 0:
				move = next(e for e in m.events if e[0] == "move-z")
				require(move[1:8] == (0, 0, (z if requested else -z) & 0xffffffff, 0, bits(13.875), 0, 1))

	rng = Random(0x30e88)
	for i in range(320):
		install(pair, TOOLS)
		pair.write(MIRROR+992, pack("<7f", *(rng.uniform(-20, 20) for _ in range(7))))
		pair.write(FLOW, bits(rng.uniform(-1.5, 2)))
		pair.write(TOOLS+0x10, bits(rng.uniform(-300, 400)))
		pair.write(TOOLS+0x98, i & 1, 1)
		pair.call("firmware_retract", TOOLS, 1-(i&1), (i >> 1) & 1)
	for address, value, requested in product((FLOW, Z_STEPS, TOOLS+0x10, *range(MIRROR+992, MIRROR+1020, 4)),
			(0, 0x80000000, 0x7f800000, 0xff800000, 0x7fc00000, 0xff800001, 1, 0x3f7fffff), (0, 1)):
		install(pair, TOOLS)
		pair.write(address, value)
		pair.write(TOOLS+0x98, 1-requested, 1)
		pair.call("firmware_retract", TOOLS, requested, int(address in (MIRROR+996, MIRROR+1012)))


def verify(pair):
	with pair.intercept("buffer_write", "relative_move", "probe_move"):
		outputs(pair)
		retract(pair)
