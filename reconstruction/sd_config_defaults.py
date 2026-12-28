"""Verify the settings mirror and transaction order in both directions."""
from itertools import product
from random import Random
from struct import pack

from unicorn import arm_const as arm

from machine import DATA, FLASH, SRAM, require
from nv_bus import INPUT
from sd_browser_start import UI
from sd_position import floating
from settings import MIRROR, configure

PROBE, VERSION = 0x7fc, 0x5dc
MAGIC, CURRENT = 0x54455354, 0x76323033
EXTRA = 0x20001cd4
NAME = "store_config_defaults"


def transactions(pair):
	return [e for e in pair.original.events if e[0] in ("store", "load")]


def initialize(pair, data, probe, version):
	pair.reset(data)
	pair.write(MIRROR+PROBE, probe)
	pair.write(MIRROR+VERSION, version)
	pair.write(UI+0x58, pack("<4f", 205.75, -24.9, 65.2, 0.125))
	pair.write(UI+0x288, pack("<2f", 88.75, -41.25))
	pair.write(EXTRA, 0x98765432)
	return pair.original


def fields(pair, rng):
	for probe, version in product((0, MAGIC, MAGIC+1), (0, CURRENT, CURRENT-1, 0xffffffff)):
		for i in range(6):
			m = initialize(pair, rng.randbytes(65536), probe, version)
			if i:
				for offset in (0x58, 0x5c, 0x60, 0x64, 0x288, 0x28c):
					pair.write(UI+offset, rng.getrandbits(32))
			configure(pair)
			pair.call(NAME)
			log = transactions(pair)
			require(m.read(MIRROR+PROBE) == MAGIC and m.read(MIRROR+VERSION) == CURRENT)
			if probe != MAGIC:
				require([e[:2] for e in log[:2]] == [("store", PROBE), ("load", PROBE)])
				log = log[2:]
			if version == CURRENT:
				require(not log and m.read(UI+0x288) == m.read(MIRROR+0x60c))
				require(m.read(EXTRA) == m.read(MIRROR+0x7c5))
				require(m.read(UI+0x219, 1) == m.read(MIRROR+0x5c1, 1))
				continue

			writes = [e for e in log if e[0] == "store"]
			require(len(writes) == len(set(e[1] for e in writes)) == 165)
			require(sum(len(e[2]) == 1 for e in writes) == 61)
			require([e[:2] for e in log[-3:]] == [("store", VERSION), ("load", VERSION), ("load", VERSION)])
			require(len(log) == 270 and m.read(MIRROR+0x7c5) == 0x98765432)
			for _, cell, data, previous in writes:
				require(m.cpu.mem_read(MIRROR+cell, len(data)) == data)
			if not i:
				require(m.cpu.mem_read(MIRROR+0x7e5, 8) == pack("<ii", 205, -24))
				require(m.cpu.mem_read(MIRROR+0x60c, 8) == pack("<ii", 88, -41))
			# Restore from the mirror after replacing all live fields with other data.
			pair.write(UI, rng.randbytes(0x380))
			pair.write(EXTRA, 0)
			pair.call(NAME)
			require(not transactions(pair))
			require(m.read(EXTRA) == 0x98765432)
			if not i:
				require(m.read(UI+0x58) == floating(205) and m.read(UI+0x5c) == floating(-24))
				require(m.read(UI+0x288) == 88 and m.read(UI+0x28c) == 0xffffffd7)


def retries(pair, failures):
	m = initialize(pair, bytes(65536), 0, CURRENT)
	configure(pair)
	for cpu in pair.machines:
		read = cpu.handlers["q5_nv_read"]

		def reset_probe(machine, *args, read=read):
			read(machine, *args)
			if len(machine.events) <= failures*2:
				machine.write(MIRROR+PROBE, 0)

		cpu.handlers["q5_nv_read"] = reset_probe
	if failures < 9:
		pair.call(NAME)
		require(len(transactions(pair)) == (failures+1)*2 and m.read(MIRROR+PROBE) == MAGIC)
		return

	# After the tenth attempt the stock application stalls, even if the
	# tenth write repaired the mirror. Bound both runs and check the loop.
	key = "q5_"+NAME
	for machine, pc in zip(pair.machines, (FLASH+pair.offsets[key], pair.entries[key])):
		try:
			machine.run(pc, (), [0]*13, 0, 10000, 0)
		except AssertionError as error:
			require(error.args[0] == "Function did not return", error)
		else:
			raise AssertionError("Unexpected return after ten probes")
		stopped = machine.cpu.reg_read(arm.UC_ARM_REG_PC)
		require(machine.cpu.mem_read(stopped, 2) == b"\xfe\xe7")
		require(len(machine.events) == 20 and machine.read(MIRROR+PROBE) == MAGIC)
	require(m.cpu.reg_read(arm.UC_ARM_REG_PC) == FLASH+0x3d94e)
	require(m.events == pair.rewrite.events)
	require(m.cpu.mem_read(SRAM, DATA) == pair.rewrite.cpu.mem_read(SRAM, DATA))


def verify(pair):
	with pair.intercept("nv_read", "nv_write"):
		hooks = [(m, m.trace_writes(SRAM, DATA)) for m in pair.machines]
		try:
			fields(pair, Random(0x3d8f8))
		finally:
			for m, h in hooks:
				m.cpu.hook_del(h)
		for count in range(10):
			retries(pair, count)

	# Real bus transfers for a new marker followed by the load path.
	m = initialize(pair, bytes(65536), 0, CURRENT)
	pair.feed(INPUT, [0]*12 + ([0]*3+[1]*8)*4)
	pair.call(NAME, limit=2000000)
	require(m.read(MIRROR+PROBE) == MAGIC)


def verify_limits(pair):
	# Perform every byte transaction in the complete default write.
	m = initialize(pair, bytes(65536), 0, 0)
	write_bytes, read_bytes = 105*4+61, 106*4
	pair.feed(INPUT, [0]*(3*write_bytes+11*read_bytes))
	pair.call(NAME, limit=80000000)
	require(m.read(MIRROR+VERSION) == CURRENT and m.read(MIRROR+0x7c5) == 0x98765432)
