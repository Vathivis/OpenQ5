"""Compare the startup writes and a separate application section for the offsets."""
from contextlib import contextmanager
from copy import copy
from itertools import product
from random import Random
from struct import pack

from elftools.elf.elffile import ELFFile
import unicorn as uc
from unicorn import arm_const as arm

import build
from machine import DATA, EXIT, FLASH, REGS, SP, SRAM, require
from sd_browser_start import UI
from sd_config_defaults import CURRENT, MAGIC, MIRROR, PROBE, VERSION, configure, transactions
from sd_files import FILE
from sd_position import floating
from sd_spi_setup import transactions as spi_transactions
from transfer import DATA as SPI_DATA, STATUS

NAME = "config_init"
CELLS = (0xe7, 0xeb, 0x122, 0x14b, 0x14f, 0x186)
MARK = 0xaa558761
SCRIPTS = [(0x854, b"M84;\0"), (0x920, b"G28;G32 S2\0"), (0x920, b"M81;\0")]
SCRIPTS.extend((4 + 0xcc*i, b"G28;\0") for i in range(7))


@contextmanager
def traces(pair):
	hooks = [(m, m.trace_writes(SRAM, DATA)) for m in pair.machines]
	try:
		yield
	finally:
		for m, h in hooks:
			m.cpu.hook_del(h)


def defaults(pair, rng):
	m = pair.original
	hits = []

	def stop(cpu, pc, size, data):
		require(size == 4 and cpu.reg_read(REGS[0]) == FILE)
		require(cpu.reg_read(arm.UC_ARM_REG_SP) == SP-72)
		for i in range(4):
			cpu.reg_write(REGS[4+i], m.read(SP-20+4*i))
		require(m.read(SP-4) == EXIT | 1)
		hits.append(pc)
		cpu.reg_write(arm.UC_ARM_REG_SP, SP)
		cpu.reg_write(arm.UC_ARM_REG_PC, EXIT | 1)

	site = FLASH+0x3f6f8
	hook = m.cpu.hook_add(uc.UC_HOOK_CODE, stop, None, site, site)
	try:
		for probe, version, pattern in product((0, MAGIC), (0, CURRENT), range(12)):
			pair.reset(rng.randbytes(65536) if pattern else bytes(65536))
			pair.write(MIRROR+PROBE, probe)
			pair.write(MIRROR+VERSION, version)
			configure(pair)
			hits.clear()
			pair.call(NAME)
			require(hits == [site] and m.read(MIRROR+VERSION) == CURRENT)
			log = transactions(pair)
			require(len(log) == 2*(probe == 0) + 270*(version == 0))
			require(m.read(UI+0x21c) == 115200 and m.read(0x2000c628, 1) == 2)
			require(m.read(UI+0x210) == floating(0.1))
			if not version:
				require(m.read(UI+0x228) == floating(78.74))
				require(m.read(UI+0x288) == floating(260) and m.read(MIRROR+0x60c) == 260)
				require(m.cpu.mem_read(UI+0x1f4, 24) == pack("<6i", -100, -60, 100, -60, 0, 100))
				hits.clear()
				pair.call(NAME)
				require(hits == [site] and not transactions(pair))
				# The stock reload copies the raw integer word, without conversion.
				require(m.read(UI+0x288) == 260)
	finally:
		m.cpu.hook_del(hook)


@contextmanager
def after_request(pair):
	# A fresh application frame. No external routine is called or modeled.
	offset = 0x3f6fc

	def start(cpu, pc, size, data):
		require(cpu.reg_read(arm.UC_ARM_REG_SP) == SP)
		for i in range(4):
			pair.original.write(SP-20+4*i, cpu.reg_read(REGS[4+i]))
		pair.original.write(SP-4, cpu.reg_read(arm.UC_ARM_REG_LR))
		pair.original.write(SP-72+16, 0)
		cpu.reg_write(arm.UC_ARM_REG_SP, SP-72)
		cpu.reg_write(REGS[4], UI)

	with (build.OUT/"compare.elf").open("rb") as stream:
		symbol, = ELFFile(stream).get_section_by_name(".symtab").get_symbol_by_name("config_after_request")
		require(symbol["st_info"]["bind"] == "STB_LOCAL")
		address = symbol["st_value"] & ~1
	view = copy(pair)
	view.entries = dict(pair.entries, q5_config_init=address)
	view.offsets = dict(pair.offsets, q5_config_init=offset)
	pc = FLASH+offset
	hook = pair.original.cpu.hook_add(uc.UC_HOOK_CODE, start, None, pc, pc)
	try:
		yield view
	finally:
		pair.original.cpu.hook_del(hook)


def spi(pair, marker):
	def read(m, dest, address, count, _):
		require(count == 4 and address in (0x600000, 0))
		require(dest == UI+0x414 if address else SP-512 <= dest < SP)
		m.events.append(("spi_read", address, count))
		m.write(dest, 0x123456 if address else marker)

	def write(m, src, address, count, _):
		require(0 < count <= 12)
		m.events.append(("spi_write", address, bytes(m.cpu.mem_read(src, count))))

	pair.mock("spi_read", read)
	pair.mock("spi_write", write)


def offsets(pair, rng):
	m = pair.original
	for mask in range(64):
		for tools, default_code in product((1, 2), (0, 4, 255)):
			marker = MARK if mask & 1 else MARK-1
			labels = (mask >> 1) & 1
			pair.reset(rng.randbytes(65536))
			configure(pair)
			spi(pair, marker)
			pair.write(UI+0x228, pack("<3f", 80, 80, 400))
			pair.write(UI+0x344, pack("<6f", 1, 2, 3, 10.625, -2.25, 4))
			pair.write(UI+0x1ed, labels, 1)
			pair.write(UI+0x85, default_code, 1)
			pair.write(UI+0x290, tools, 1)
			pair.write(UI+0x33d, bytes([1, 2, 3]))
			targets = (0, 0, 0, 850, -180, 0)
			for i, (cell, value) in enumerate(zip(CELLS, targets)):
				pair.write(MIRROR+cell, (value ^ (mask >> i & 1)) & 0xffffffff)
			pair.call(NAME)
			require(m.cpu.mem_read(UI+0x35c, 24) == pack("<6i", *targets))
			require(m.cpu.mem_read(UI+0x33d, 3) == (b"\0\0\3" if tools == 2 else b"\1\2\3"))
			changed = [cell for i, cell in enumerate(CELLS) if mask >> i & 1]
			if default_code and not labels:
				changed.append(0x608)
				require(m.read(UI+0x84, 1) == default_code)
			require([e[1] for e in transactions(pair) if e[0] == "store"] == changed)
			require([e[1:] for e in m.events if e[0] == "spi_write"] == ([] if marker == MARK else SCRIPTS))
			require(m.read(UI+0x414) == 0x123456)
	for i in range(100):
		pair.reset(rng.randbytes(65536))
		configure(pair)
		spi(pair, MARK)
		pair.call(NAME)


def bus(pair):
	# Keep all offsets zero and compare the two reads followed by all
	# program transactions through the shared SPI and GPIO routines.
	for marker in (MARK, 0):
		pair.reset()
		replies, frames = [], []
		for address, value in ((0x600000, 0x123456), (0, marker)):
			frames.append(b"\x03"+address.to_bytes(3, "big")+b"\xa5"*4)
			replies.extend([0]*4+list(pack("<I", value)))
		if marker != MARK:
			for address, payload in SCRIPTS:
				frame = b"\x02"+address.to_bytes(3, "big")+payload
				frames.extend((b"\x06", frame, b"\x05\xa5"))
				replies.extend([0]*(len(frame)+3))
		pair.feed(SPI_DATA, replies)
		pair.feed(STATUS, [3, 3]*len(replies))
		pair.call(NAME, limit=2000000)
		require(spi_transactions(pair.original) == frames)


def verify(pair):
	rng = Random(0x3f30a)
	with pair.intercept("nv_read", "nv_write"), traces(pair):
		defaults(pair, rng)
	with after_request(pair) as view:
		with pair.intercept("nv_read", "nv_write", "spi_read", "spi_write"), traces(pair):
			offsets(view, rng)
		bus(view)
