"""Verify every write of a QR encode for the accepted panel field, including aliases."""
from collections import Counter, deque
from contextlib import contextmanager, ExitStack

import unicorn as uc

from display_identifier_board import ALPHA, LOWER
from display_identifier_span_board import BASE, project
from display_panel_linked import Standalone, startup
from display_qr_data_test import BITS, SEGMENTS
from display_qr_field_linked import INPUT, identifiers
from display_qr_grid_test import GRID, WORDS, COUNT, SIZE, LEVEL
from display_qr_test import VERSION, MASK, check_parity
from display_resources_linked import PanelResources
from machine import DATA, FLASH, SRAM, difference, require
from transfer_status import DEVICE, status


END = MASK+4


@contextmanager
def observe(m):
	"""Use the same SRAM bytes and extent. A write hook perturbs predicated ARM stores."""
	u = m.cpu
	size = 0x2000
	ram = bytearray(u.mem_read(SRAM, size))
	writes = []

	def read(cpu, offset, width, _):
		return int.from_bytes(ram[offset:offset+width], "little")

	def write(cpu, offset, width, value, _):
		ram[offset:offset+width] = value.to_bytes(width, "little")
		writes.append((SRAM+offset, width, value))

	u.mem_unmap(SRAM, size)
	u.mmio_map(SRAM, size, read, None, write, None)
	u.ctl_flush_tb()
	try:
		yield writes
	finally:
		u.mem_unmap(SRAM, size)
		u.mem_map(SRAM, size, uc.UC_PROT_READ | uc.UC_PROT_WRITE)
		u.mem_write(SRAM, bytes(ram))
		u.ctl_flush_tb()


def check_sequence(m, before, writes, version):
	"""Replay all stores and independently regenerate placement through final colors."""
	require(writes[:2] == [(LEVEL, 4, 0), (MASK, 4, 0)])
	if not version:
		require(len(writes) == 2)
		return
	counts = [v for a, n, v in writes if a == SEGMENTS]
	peak = max(counts)
	require(counts == list(range(peak+1))+list(range(peak-1, counts[-1]-1, -1)))
	bits = [v for a, n, v in writes if a == BITS]
	require(bits[0] == 0 and bits == sorted(set(bits)) and bits[-1] <= 224)
	size = 17 + version*4
	total, degree = (26, 7) if version == 1 else (44, 10)
	words = bytes(m.cpu.mem_read(WORDS, total))
	check_parity(words, degree)
	require(m.read(COUNT) == total and m.read(SIZE) == size)
	require(writes.index((VERSION, 4, version)) < writes.index((COUNT, 4, total)) < writes.index((SIZE, 4, size)))
	cells = bytearray(before)
	trace = deque(writes)

	def consume():
		address, width, value = trace.popleft()
		require(BASE <= address and address+width <= END, hex(address))
		cells[address-BASE:address-BASE+width] = value.to_bytes(width, "little")
		return address, width, value

	def expect(addr, color):
		actual = consume()
		require(actual == (addr, 1, color), hex(addr), color, actual)

	while trace[0][0] != SIZE:
		consume()
	consume()
	# The clear is 441 bytes even when side is 25. Check the subsequent
	# finder, separator, alignment and timing stores before placement.
	for i in range(0, 440, 4):
		require(consume() == (GRID+i, 4, 0))
	expect(GRID+440, 0)
	stamps = 0
	while trace[0][2] in (0x20, 0x30):
		require(consume()[1] == 1)
		stamps += 1
	require(stamps == (238 if version == 1 else 271))
	projected, placement = project(cells, size, words)
	for addr, value in placement:
		expect(addr, value)
	require(cells == projected)
	require(sum(addr < GRID for addr, value in placement) == (0 if version == 1 else 31))

	# Mask zero traverses y first. Because the physical stride stays 21,
	# later visits must see values written by earlier columns.
	for y in range(size):
		for x in range(size):
			addr = GRID+x*21+y
			value = cells[addr-BASE]
			if not value & 32:
				expect(addr, (value & 0xfe) | ((value >> 1 ^ (1+x+y)) & 1))

	# Level L, mask 0. Check the fixed copy, remote row, dark cell and column.
	colors = [0x30 if 0x77c4 & (1 << bit) else 0x20 for bit in range(15)]
	fixed = [8*21+y for y in range(9) if y != 6]
	fixed.extend(x*21+8 for x in range(7, -1, -1) if x != 6)
	for cell, color in zip(fixed, colors, strict=True):
		expect(GRID+cell, color)
	for index, color in enumerate(colors[:8]):
		expect(GRID+21*(size-1-index)+8, color)
	for index, color in enumerate([0x30]+colors[8:]):
		expect(GRID+8*21+size-8+index, color)

	# Final colors traverse x first, with repeated writes at aliased cells.
	for x in range(size):
		for y in range(size):
			addr = GRID+21*x+y
			expect(addr, int(bool(cells[addr-BASE] & 0x11)))
	require(not trace and m.cpu.mem_read(BASE, END-BASE) == cells)


def audit_layout(stock):
	"""Check the selection limits and long-block branches without placing large symbols."""
	# The encoder starts at level L. Each layout row has two block groups.
	def read(version, field):
		return stock.read(FLASH+0x5cc48+74*version+field, 2)

	def first(group, size):
		return next(v for v in group if size <= read(v, 4))

	require(first(range(10, 27), 400) == 13)
	require(first(range(27, 41), 400) == 27)
	require(read(27, 2) == 1828 and read(27, 4) == 1468)
	require(read(0, 0x1a) == read(0, 0x32) == 0)
	long_blocks = {}
	for version in range(1, 14):
		total, capacity = read(version, 2), read(version, 4)
		a, n, short = [read(version, field) for field in (0x1a, 0x1c, 0x1e)]
		b, m, long = [read(version, field) for field in (0x32, 0x34, 0x36)]
		require(a*n+b*m == total and a*short+b*long == capacity)
		if b:
			require(long == short+1 and m-long == n-short)
			long_blocks[version] = long
		# The word clear precedes the second lookup at 0x59ec6.
		require((WORDS+total > VERSION) == (version >= 12))
	require(long_blocks == {10: 69, 12: 93})
	require((long_blocks[10]-1) % 4 == 0)


def exercise(pair, full=False):
	m = pair.rewrite
	startup(pair)
	reset = bytes(m.cpu.mem_read(SRAM, 65536))
	resources = PanelResources(m, pair.entries)
	fields = list(dict.fromkeys(identifiers()))
	subset = list(dict.fromkeys([ALPHA, LOWER, *fields[:81:4], *fields[81::17]]))
	counts = Counter()
	stores = 0
	with ExitStack() as stack:
		for unit in pair.machines:
			stack.enter_context(resources.attach(unit, original=unit is not m))
		for field in fields if full else subset:
			require(len(field) == 20)
			pair.write(SRAM, reset)
			record = status(device=field)
			pair.write(INPUT, record)
			pair.call("transfer_status", INPUT, len(record))
			require(m.cpu.mem_read(DEVICE, 21) == field+b"\0")
			repeat = field in (ALPHA, LOWER, fields[0])
			if repeat:
				plain = bytes(m.cpu.mem_read(SRAM, DATA))
			before = bytes(m.cpu.mem_read(BASE, END-BASE))
			with ExitStack() as buses:
				logs = [buses.enter_context(observe(unit)) for unit in pair.machines]
				got = pair.call("qr_encode", DEVICE, results=1, limit=1800000)
			require(got == int(bool(field[0])))
			if logs[0] != logs[-1]:
				raise AssertionError("Encoder stores", field, difference(logs[0], logs[-1]))
			version = m.read(VERSION) if got else 0
			check_sequence(m, before, logs[-1], version)
			counts[version] += 1
			stores += len(logs[-1])
			if repeat:
				after = bytes(m.cpu.mem_read(SRAM, DATA))
				pair.write(SRAM, plain)
				require(pair.call("qr_encode", DEVICE, results=1, limit=1800000) == got)
				require(m.cpu.mem_read(SRAM, DATA) == after)
	require(set(counts) == {0, 1, 2})
	if full:
		require(counts == {0: 1, 1: 418, 2: 246} and stores == 1096758)
	return counts, stores


def self_test(sections, entries, full=False):
	pair = Standalone(sections, entries)
	exercise(pair, full)
	return pair.count


def verify(pair, full=False):
	pair.reset()
	audit_layout(pair.original)
	exercise(pair, full)
