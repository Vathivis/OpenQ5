"""Verify the mapped constructors, their callback arguments and their order."""
from contextlib import contextmanager
from itertools import product
from random import Random
from struct import pack

import unicorn as uc
from unicorn import arm_const as arm

from machine import EXIT, FLASH, REGS, SP, require

TIMERS = 0x2000ba8c
MOTION = 0x20001f18
MIRROR = 0x20009a28
ARRAY = 0x20005000
TABLE = 0x20004800
BASES = (0x40012c00, 0x40000000, 0x40000400, 0x40000800, 0x40000c00, 0x40001000, 0x40001400, 0x40013400)


@contextmanager
def translate(pair, name, setup):
	"""Pass native Thumb addresses to each copy of an indirect call."""
	key = "q5_" + name
	m = pair.rewrite
	pc = pair.entries[key]
	hook = m.cpu.hook_add(uc.UC_HOOK_CODE, setup, None, pc, pc)
	try:
		yield
	finally:
		m.cpu.hook_del(hook)
		m.cpu.ctl_flush_tb()


def arrays(pair, rng):
	def native(cpu, pc, size, data):
		if cpu.reg_read(REGS[1]):
			cpu.reg_write(REGS[1], pair.entries["q5_clear_halfword"] | 1)

	for i in range(32):
		pair.write(ARRAY, rng.randbytes(128))
		pair.call("clear_halfword", ARRAY+2*i)
	with translate(pair, "construct_array", native):
		for stride, count, init in product((0, 2, 4, 6, 32), (0, 1, 2, 8, 63), (0, FLASH+0x2260f)):
			data = bytearray(rng.randbytes(2048))
			pair.write(ARRAY, bytes(data))
			require(pair.call("construct_array", ARRAY, init, stride, count, results=1) == ARRAY)
			if init:
				for i in range(count):
					data[i*stride:i*stride+2] = bytes(2)
			require(pair.original.cpu.mem_read(ARRAY, len(data)) == data)


def objects(pair, rng):
	for _ in range(48):
		timer = bytearray(rng.randbytes(8*0x24))
		pair.write(TIMERS, bytes(timer))
		pair.call("init_timer_objects")
		for i, base in enumerate(BASES):
			timer[i*0x24] = i+1
			timer[i*0x24+4:i*0x24+8] = pack("<I", base)
		require(pair.original.cpu.mem_read(TIMERS, len(timer)) == timer)
		data = rng.randbytes(32)
		word = rng.getrandbits(32)
		pair.write(MIRROR+0x400, word)
		pair.write(MOTION+0x1f4, data)
		pair.call("init_motion_objects")
		require(pair.original.read(MOTION+0x12c) == word)
		for i in range(0, 32, 4):
			require(pair.original.read(MOTION+0x1f4+i) == int.from_bytes(data[i:i+4], "little") & 0xffff0000)


def callbacks(pair, rng):
	for count in range(12):
		calls = [rng.choice(("init_timer_objects", "init_motion_objects", "serial_init")) for i in range(count)]
		def table(address):
			return b"".join(pack("<I", (address("q5_"+name)+1-TABLE-4*i) & 0xffffffff)
				for i, name in enumerate(calls))
		stock = table(lambda key: FLASH+pair.offsets[key])
		linked = table(pair.entries.__getitem__)
		pair.write(TABLE, stock)

		def translate_table(cpu, pc, size, data):
			cpu.mem_write(TABLE, linked)

		# The table itself is fixture data. Restore it after the last callback.
		with translate(pair, "run_constructors", translate_table):
			with pair.intercept("init_timer_objects", "init_motion_objects", "serial_init"):
				def capture(name):
					def call(m, *_):
						m.events.append((name,))
						if m is pair.rewrite and len(m.events) == count:
							m.write(TABLE, stock)
					return call
				for name in ("init_timer_objects", "init_motion_objects", "serial_init"):
					pair.mock(name, capture(name))
				pair.call("run_constructors", TABLE, TABLE+4*count)
			require([event[0] for event in pair.original.events] == calls)
		pair.original.cpu.ctl_flush_tb()


@contextmanager
def constructor_boundary(pair, extra_frame=0):
	m = pair.original
	hits = []
	def boundary(cpu, pc, size, data):
		slot = cpu.reg_read(REGS[4])-FLASH
		hits.append(slot)
		if slot != 0x730f8:
			return
		# Stop at the BLX instruction. Do not fetch the third constructor.
		require(cpu.reg_read(arm.UC_ARM_REG_SP) == SP-24-extra_frame)
		require(m.read(SP-4) == EXIT | 1)
		cpu.reg_write(REGS[4], m.read(SP-8))
		cpu.reg_write(REGS[5], m.read(SP-16-extra_frame))
		cpu.reg_write(arm.UC_ARM_REG_SP, SP)
		cpu.reg_write(arm.UC_ARM_REG_PC, EXIT | 1)

	pc = FLASH+0x72fbe
	hook = m.cpu.hook_add(uc.UC_HOOK_CODE, boundary, None, pc, pc)
	m.cpu.ctl_flush_tb()
	try:
		yield hits
	finally:
		m.cpu.hook_del(hook)
		m.cpu.ctl_flush_tb()


def first_two(pair, rng):
	with constructor_boundary(pair) as hits:
		for _ in range(16):
			pair.reset(rng.randbytes(65536))
			hits.clear()
			pair.call("startup_constructors")
			require(hits == [0x730f0, 0x730f4, 0x730f8])


def verify(pair):
	rng = Random(0x730f0)
	pair.reset()
	arrays(pair, rng)
	objects(pair, rng)
	callbacks(pair, rng)
	first_two(pair, rng)
