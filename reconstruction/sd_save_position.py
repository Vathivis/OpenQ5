"""Verify the pause position, the save threshold and EEPROM readback ordering."""
from itertools import product
from random import Random
from struct import pack

from machine import require
from nv_bus import INPUT, bits
from settings import MIRROR, configure
from sd_files import FILE
from sd_position import RECORD, CURRENT, AXES, floating, record

STATE = FILE+0x944
FIELDS = (0x44d, 0x451, 0x455, 0x465)
LIVE = (CURRENT, CURRENT+4, CURRENT+8, AXES+12)
LIMIT = 0x3c23d70b


def initialize(pair, current, previous, state=2):
	pair.write(STATE, state, 1)
	for offset, src, value, old in zip(FIELDS, LIVE, current, previous):
		pair.write(src, value)
		pair.write(MIRROR+offset, old)


def expected(pair, current, previous, mask, state=2):
	initialize(pair, current, previous, state)
	events = []
	for i, (offset, value, old) in enumerate(zip(FIELDS, current, previous)):
		if state == 2 and mask & (1 << i):
			events.extend([("store", offset, pack("<I", value), old),
				("write", MIRROR+offset, 4, value), ("load", offset, 4, value)])
	pair.call("save_resume_position")
	require(pair.original.events == events, events, pair.original.events)


def threshold(pair, rng):
	pair.reset(rng.randbytes(65536))
	with pair.intercept("nv_write", "nv_read"):
		configure(pair)
		hooks = [(m, m.trace_writes(RECORD, 73)) for m in pair.machines]
		try:
			for state in range(256):
				expected(pair, (floating(1),)*4, (0,)*4, 15, state)
			for mask, negative, reverse in product(range(16), (0, 0x80000000), (0, 1)):
				values = tuple((LIMIT if mask & (1 << i) else LIMIT-1) | negative for i in range(4))
				zeros = (0,)*4
				expected(pair, zeros if reverse else values, values if reverse else zeros, mask)
			special = (0, 1, 0x80000000, 0x807fffff, 0x00800000, 0x7f7fffff,
				0x7f800000, 0xff800000, 0x7f800001, 0x7fc08001, 0xffc00001, 0xffffffff)
			for i, value in product(range(4), (*range(LIMIT-16, LIMIT+17), *special)):
				current = [0]*4
				current[i] = value
				save = LIMIT <= (value & 0x7fffffff) <= 0x7f800000
				expected(pair, current, (0,)*4, (1 << i) if save else 0)
			for _ in range(512):
				current, old = (tuple(rng.getrandbits(32) for i in LIVE) for _ in range(2))
				initialize(pair, current, old)
				pair.call("save_resume_position")
				# A second call with unchanged positions cannot repeat a write.
				pair.call("save_resume_position")
				require(not pair.original.events)
		finally:
			for m, hook in hooks:
				m.cpu.hook_del(hook)


def round_trip(pair):
	# Exercise the shared EEPROM driver with disagreeing readback, followed
	# by the real restore path. These samples represent ACKs and data bits.
	for mask in (1, 2, 4, 8, 15):
		pair.reset()
		xyz_e = tuple(floating(x) if mask & (1 << i) else 0 for i, x in enumerate((-2, 7, 105, 23)))
		xyz_commands = (floating(5), floating(6), floating(9))
		record(pair, 0xa7, 0x765432, words=(0, 0, 0, *xyz_commands, 0))
		initialize(pair, xyz_e, (0,)*4)
		pair.feed(INPUT, ([0]*12 + ([0]*3+bits(0xab))*4)*mask.bit_count())
		pair.call("save_resume_position", limit=6000000)
		m = pair.original
		require(tuple(m.read(MIRROR+i) for i in FIELDS) == xyz_e)
		pair.write(CURRENT, b"\xcd"*12)
		pair.write(AXES, b"\xcd"*16)
		pair.call("resume_position", FILE)
		require(tuple(m.read(src) for src in LIVE) == xyz_e)
		require(tuple(m.read(AXES+i*4) for i in range(3)) == xyz_commands)


def verify(pair):
	threshold(pair, Random(0x9a2c))
	round_trip(pair)
