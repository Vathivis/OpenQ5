"""Trace selected storage fields before and after the unobserved config call."""
from contextlib import contextmanager
from itertools import product
from random import Random
from struct import pack

import unicorn as uc
from unicorn import arm_const as arm

from board_link import CONFIG_FILE
from machine import EXIT, FLASH, REGS, SP, require
import sd_config_init as c
from sd_config_init import MIRROR, UI
from startup_services import answer

# Live displacement, mirror cell, live width, store width and cold value.
# These are observations of config_init and store_config_defaults.
# They do not associate file keys with the missing parser.
SLOTS = (
	(0x04, 0x5e0, 4, 4, 0), (0x08, 0x5e4, 4, 4, 0xffffff),
	(0x0c, 0x5e8, 4, 4, 0), (0x10, 0x5ec, 4, 4, 0xffffff),
	(0x14, 0x5f4, 4, 4, 0xffffff), (0x18, 0x5f0, 4, 4, 0),
	(0x1c, 0x5f8, 4, 4, 0), (0x20, 0x5fc, 4, 4, 0xffffff),
	(0x84, 0x608, 1, 1, 3), (0x92, 0x600, 1, 4, 0),
	(0x9a, 0x618, 1, 1, 0), (0x9b, 0x61c, 1, 1, 1),
	(0x9c, 0x620, 1, 1, 1), (0x9d, 0x624, 1, 1, 0),
	(0xc0, 0x7c4, 1, 1, 0), (0xc1, 0x634, 1, 1, 0), (0xc2, 0x638, 1, 1, 4),
	*((0xc4+4*i, 0x63c+4*i, 4, 4, value)
		for i, value in enumerate((50, 50, 180, 50, 180, 180, 50, 180, 105, 105, 1500, 3000))),
)


def read(m, live):
	return tuple(m.read(UI+offset, width) if live else m.read(MIRROR+cell, stored)
		for offset, cell, width, stored, _ in SLOTS)


def narrowed(values):
	return tuple(value & ((1 << (8*slot[2]))-1) for slot, value in zip(SLOTS, values, strict=True))


@contextmanager
def observe(pair):
	seen = []
	u = pair.original.cpu
	def enter(cpu, pc, width, unused):
		require(width == 2 and cpu.reg_read(arm.UC_ARM_REG_SP) == SP-72)
		require(cpu.reg_read(REGS[4]) == UI and pair.original.read(SP-4) == EXIT | 1)
		seen.append((cpu.reg_read(REGS[0]), read(pair.original, True), read(pair.original, False)))

	site = FLASH+0x3f6fc
	handle = u.hook_add(uc.UC_HOOK_CODE, enter, None, site, site)
	u.ctl_flush_tb()
	try:
		yield seen
	finally:
		u.hook_del(handle)
		u.ctl_flush_tb()


def step(pair, seen, rng, restored, marker, labels, code, variant):
	# Deliberately unequal scales and exact binary fractions distinguish
	# all six source slots and truncation in either direction.
	scales = pack("<3f", 79.5, 82.25, 389.5)
	offsets = pack("<6f", 7, -13, -5, -12.75, 4.875, -9)
	steps = (0, 0, 0, -1013, 400, 0)
	returned = (0, 1, 0x80000000, 0xffffffff)[variant]
	tools = (1, 2, 0xff, 2)[variant]
	pair.reset(rng.randbytes(65536))
	pair.write(MIRROR+c.PROBE, c.MAGIC)
	pair.write(MIRROR+c.VERSION, c.CURRENT if restored else 0)
	pair.write(UI+0x85, code ^ 0xff, 1)
	for i, cell in enumerate(c.CELLS):
		pair.write(MIRROR+cell, (steps[i] ^ ((i+variant) & 1)) & 0xffffffff)
	initial = []
	staged = []
	for i, (_, cell, width, stored, default) in enumerate(SLOTS):
		word = 0xa3020080+i if stored == 4 else 0x80+i
		pair.write(MIRROR+cell, word, stored)
		initial.append(word if restored else default)
		staged.append(0x5b01000c+i if width == 4 else 0x40+i)
	initial = tuple(initial)
	active = tuple(staged) if variant & 1 else narrowed(initial)

	def reply(m):
		require(m.read(MIRROR+c.VERSION) == c.CURRENT)
		require(read(m, True) == narrowed(initial) and read(m, False) == initial)
		require(m.read(UI+0x85, 1) == code ^ 0xff)
		# This is a hypothetical set of RAM edits, never a file parser.
		if variant & 1:
			for (offset, _, width, _, _), value in zip(SLOTS, active, strict=True):
				m.write(UI+offset, value, width)
		m.write(UI+0x85, code, 1)
		m.write(UI+0x1ed, labels, 1)
		m.write(UI+0x228, scales)
		m.write(UI+0x290, tools, 1)
		m.write(UI+0x33d, bytes((11, 12, 13)))
		m.write(UI+0x344, offsets)
		return returned

	c.configure(pair)
	c.spi(pair, marker)
	seen.clear()
	with answer(pair, CONFIG_FILE, reply):
		pair.call("config_init", masked=variant >> 1)
	require(seen == [(returned, active, initial)], seen)
	m = pair.original
	live, cells = list(active), list(initial)
	store_language = not labels and code != 0
	if store_language:
		live[8] = cells[8] = code
	require(read(m, True) == tuple(live) and read(m, False) == tuple(cells))
	require(m.read(UI+0x85, 1) == code and m.read(UI+0x1ed, 1) == labels)
	require(m.cpu.mem_read(UI+0x344, 24) == bytes(12)+offsets[12:20]+bytes(4))
	require(m.cpu.mem_read(UI+0x35c, 24) == pack("<6i", *steps))
	require(m.cpu.mem_read(UI+0x33d, 3) == (b"\0\0\r" if tools == 2 else b"\x0b\x0c\r"))
	require(m.read(UI+0x414) == 0x123456)
	split = m.events.index(("service", CONFIG_FILE))
	before, after = m.events[:split], m.events[split+1:]
	writes = {e[1]: e[2] for e in before if e[0] == "store"}
	if restored:
		require(not writes)
	else:
		for _, cell, _, stored, default in SLOTS:
			require(writes[cell] == default.to_bytes(stored, "little"))
	changed = [(cell, pack("<i", steps[i])) for i, cell in enumerate(c.CELLS) if (i+variant) & 1]
	if store_language:
		changed.append((0x608, bytes([code])))
	require([e[1:3] for e in after if e[0] == "store"] == changed)
	require([e[1:] for e in after if e[0] == "spi_read"] == [(0x600000, 4), (0, 4)])
	require([e[1:] for e in after if e[0] == "spi_write"] == ([] if marker == c.MARK else c.SCRIPTS))
	pair.call("store_config_defaults", masked=variant >> 1)
	require(not c.transactions(pair))
	require(read(m, True) == narrowed(cells) and read(m, False) == tuple(cells))
	require(m.read(UI+0x85, 1) == code)


def verify(pair):
	rng = Random(0x3f6fc)
	with pair.intercept("nv_read", "nv_write", "spi_read", "spi_write"), c.traces(pair), observe(pair) as seen:
		for args in product((False, True), (c.MARK, c.MARK ^ 1), (0, 1, 255), (0, 3, 0x80, 255), range(4)):
			step(pair, seen, rng, *args)
