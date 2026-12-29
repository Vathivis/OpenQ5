"""Verify the standalone panel encoder and compare only the defined stock stages."""
from collections import Counter
from functools import lru_cache

import unicorn as uc
from unicorn import arm_const as arm

from display_panel_linked import entry, invoke, startup
from display_qr_data_test import BITS, PAYLOAD
from display_qr_field_linked import ALPHABET, INPUT, identifiers
from display_qr_grid_test import GRID, COUNT, SIZE, WORDS
from display_qr_test import VERSION, check_parity, install
from machine import DATA, EXIT, Machine, REGS, SP, SRAM, require
from transfer_status import DEVICE, status


FIELD, OUTPUT = SRAM+0xc000-20, SRAM+0xe100
OUTPUT_BYTES = 80
GUARD = b"\xb6"*4096
STACK = SRAM+DATA


class Isolated:
	def __init__(self, sections, routine):
		self.m = Machine(sections, {})
		self.routine = routine
		self.count = self.stack = 0
		# The planner, parity pointers and the rest of the low globals
		# are inaccessible. The last input byte borders a no-access page.
		self.m.cpu.mem_protect(SRAM, 0xb000, uc.UC_PROT_NONE)
		self.m.cpu.mem_protect(SRAM+0xb000, 4096, uc.UC_PROT_READ)
		self.m.cpu.mem_protect(SRAM+0xc000, 8192, uc.UC_PROT_NONE)
		self.m.write(SRAM+0xe000, GUARD)

	def encode(self, field):
		require(len(field) == 20)
		m = self.m
		m.write(FIELD, field)
		m.write(STACK, GUARD)
		side = invoke(m, self.routine, (OUTPUT, FIELD), results=1, limit=500000)
		self.count += 1
		require(not m.events and m.cpu.mem_read(FIELD, 20) == field)
		page = bytes(m.cpu.mem_read(SRAM+0xe000, 4096))
		require(page[:0x100] == GUARD[:0x100] and page[0x150:] == GUARD[0x150:])
		stack_use = len(bytes(m.cpu.mem_read(STACK, SP-STACK)).lstrip(GUARD[:1]))
		self.stack = max(self.stack, stack_use)
		require(stack_use <= 256 and m.cpu.mem_read(SP, 256) == GUARD[:256])
		symbol = page[0x100:0x100+OUTPUT_BYTES]
		require(symbol[0] == side and side in (0, 21, 25))
		require(int.from_bytes(symbol[1:], "little") >> (side*side) == 0)
		return symbol


@lru_cache(maxsize=2)
def fixed(size):
	# Derive fixed modules by distance from the finder and alignment
	# centers. Validate both format copies before reading the payload.
	points = {}
	for cx, cy in ((3, 3), (3, size-4), (size-4, 3)):
		for x in range(max(0, cx-4), min(size, cx+5)):
			for y in range(max(0, cy-4), min(size, cy+5)):
				points[x, y] = max(abs(x-cx), abs(y-cy)) in (0, 1, 3)
	if size == 25:
		for x in range(16, 21):
			for y in range(16, 21):
				points[x, y] = max(abs(x-18), abs(y-18)) != 1
	for k in range(8, size-8):
		points[k, 6] = points[6, k] = not k%2
	first = [(8, i) for i in (0, 1, 2, 3, 4, 5, 7, 8)] + [(i, 8) for i in (7, 5, 4, 3, 2, 1, 0)]
	second = [(size-i-1, 8) for i in range(8)] + [(8, i) for i in range(size-7, size)]
	for bit, (a, b) in enumerate(zip(first, second, strict=True)):
		points[a] = points[b] = (0x77c4 >> bit) & 1
	points[8, size-8] = 1
	require(size*size-len(points) == (208 if size == 21 else 359))
	return points


def modules(symbol):
	side = symbol[0]
	data = int.from_bytes(symbol[1:], "little")
	return {(x, y): (data >> (y*side+x)) & 1 for y in range(side) for x in range(side)}


def extract(symbol):
	size = symbol[0]
	require(size in (21, 25))
	grid = modules(symbol)
	for location, expected in fixed(size).items():
		require(grid.pop(location) == expected, "Fixed module", location)
	# Decode columns in pairs, removing the timing column up front.
	columns = [x for x in reversed(range(size)) if x != 6]
	bits = []
	for n, pair in enumerate(zip(columns[::2], columns[1::2], strict=True)):
		for y in (range(size) if n%2 else reversed(range(size))):
			for x in pair:
				if (x, y) in grid:
					bits.append(grid.pop((x, y)) ^ (x%2 == y%2))
	require(not grid)
	count, parity = (26, 7) if size == 21 else (44, 10)
	require(bits[count*8:] == [0]*(0 if size == 21 else 7))
	words = bytes(sum(bits[8*i+j] << (7-j) for j in range(8)) for i in range(count))
	check_parity(words, parity)
	return words


def decode(symbol, field):
	"""Recover bytes from the finished grid without consulting any C workspace."""
	expected = field.split(b"\0", 1)[0]
	if not expected:
		require(symbol == bytes(OUTPUT_BYTES))
		return set()
	words = extract(symbol)
	capacity = 19 if symbol[0] == 21 else 34
	value = int.from_bytes(words[:capacity], "big")
	at = 0

	def read(n):
		nonlocal at
		at += n
		require(at <= 8*capacity)
		return (value >> (8*capacity-at)) & ((1 << n)-1)

	out = bytearray()
	modes = set()
	while len(out) < len(expected):
		mode = read(4)
		require(mode in (1, 2, 4, 8), mode)
		modes.add(mode)
		count = read({1: 10, 2: 9, 4: 8, 8: 8}[mode])
		require(0 < count <= 20)
		if mode == 1:
			while count:
				length = min(count, 3)
				group = read((0, 4, 7, 10)[length])
				require(group < 10**length)
				out.extend(str(group).zfill(length).encode())
				count -= length
		elif mode == 2:
			for _ in range(count//2):
				a, b = divmod(read(11), 45)
				out.extend((ALPHABET[a], ALPHABET[b]))
			if count%2:
				out.append(ALPHABET[read(6)])
		elif mode == 4:
			out.extend(read(8) for _ in range(count))
		else:
			for _ in range(count):
				page, low = divmod(read(13), 192)
				out.extend(((0x8140 if page < 31 else 0xc140)+256*page+low).to_bytes(2, "big"))
	require(out == expected and at <= 220 and (at <= 152) == (symbol[0] == 21))
	require(read(min(4, capacity*8-at)) == 0 and read(-at%8) == 0)
	require(words[at//8:capacity] == (b"\xec\x11"*17)[:capacity-at//8])
	return modes


def boundaries():
	# Exact fit at 152 bits leaves no space for a terminator. Test the
	# transitions to a partial terminator and to the next version.
	cases = (
		(146, b"7"*7+b"x"*12), (147, b"9"*5+b"b"*13), (148, b"z"*17),
		(149, b"B"*8+b"x"*10), (150, b"0"*6+b"r"*13),
		(152, b"1234"+b"x"*14), (152, b"Z"*10+b"y"*9),
		(153, b"Z"*13+b"u"*7),
	)
	return {(text+b"\0").ljust(20, b"!")[:20]: bits for bits, text in cases}


def fields():
	return list(dict.fromkeys([*identifiers(), *boundaries()]))


def verify(sections, routine):
	encoder = Isolated(sections, routine)
	results, modes = {}, set()
	for field in fields():
		symbol = encoder.encode(field)
		modes.update(decode(symbol, field))
		require(encoder.encode(field) == symbol)
		results[field] = symbol
	for field in reversed(results):
		require(encoder.encode(field) == results[field])
	counts = Counter(s[0] for s in results.values())
	require(counts == {0: 1, 21: 425, 25: 247} and modes == {1, 2, 4, 8})
	return dict(fields=len(results), calls=encoder.count, blank=counts[0], small=counts[21], large=counts[25],
		observed_stack=encoder.stack)


def stop_before_grid(pair):
	# Stop both reference machines at the entry to pattern generation.
	# Neither draws a version 2 matrix or writes a byte before the grid.
	for machine in pair.machines:
		u = machine.cpu
		unmodified = bytes(u.mem_read(SRAM, GRID-SRAM))
		u.context_restore(machine.initial)
		u.reg_write(arm.UC_ARM_REG_SP, SP)
		u.reg_write(arm.UC_ARM_REG_LR, EXIT | 1)
		u.reg_write(REGS[0], DEVICE)
		stop = entry(pair, machine, "q5_qr_patterns")
		# An explicit hook and translation cache flush are necessary when a
		# previous version 1 call has already translated the destination.
		hook = u.hook_add(uc.UC_HOOK_CODE, lambda cpu, *_: cpu.emu_stop(), None, stop, stop)
		try:
			u.ctl_flush_tb()
			u.emu_start(entry(pair, machine, "q5_qr_encode") | 1, EXIT, count=500000)
		finally:
			u.hook_del(hook)
			u.ctl_flush_tb()
		require(u.reg_read(arm.UC_ARM_REG_PC) == stop)
		require(u.mem_read(SRAM, GRID-SRAM) == unmodified)
		require(machine.read(VERSION) == 2 and machine.read(SIZE) == 25 and machine.read(COUNT) == 44)
	require(pair.original.cpu.mem_read(SRAM, DATA) == pair.rewrite.cpu.mem_read(SRAM, DATA))


def reference(pair, sections, routine):
	"""Compare all words, with a full grid comparison only for version 1."""
	pair.reset()
	startup(pair)
	install(pair)
	initial = bytes(pair.rewrite.cpu.mem_read(SRAM, DATA))
	encoder = Isolated(sections, routine)
	m = pair.original
	before = pair.counts.copy()
	full = stopped = 0
	edges = boundaries()
	for field in fields():
		pair.write(SRAM, initial)
		record = status(device=field)
		pair.write(INPUT, record)
		pair.call("transfer_status", INPUT, len(record))
		require(m.cpu.mem_read(DEVICE, 21) == field+b"\0")
		symbol = encoder.encode(field)
		data = field.split(b"\0", 1)[0]
		if not data:
			require(pair.call("qr_encode", DEVICE, results=1) == 0 and not symbol[0])
			continue
		require(pair.call("qr_payload", DEVICE, len(data), 0, results=1) == 1)
		bits = m.read(BITS)
		if field in edges:
			require(bits == edges[field])
		require(0 < bits <= 220 and symbol[0] == (21 if bits <= 152 else 25))
		words = extract(symbol)
		require(m.cpu.mem_read(PAYLOAD, (bits+7)//8) == words[:(bits+7)//8])
		if bits <= 152:
			require(pair.call("qr_encode", DEVICE, results=1, limit=1800000) == 1)
			require(m.read(SIZE) == 21 and m.read(COUNT) == 26)
			grid = m.cpu.mem_read(GRID, 441)
			require(all(grid[x*21+y] == v for (x, y), v in modules(symbol).items()))
			full += 1
		else:
			stop_before_grid(pair)
			stopped += 1
		require(m.cpu.mem_read(WORDS, len(words)) == words)
	require(full == 425 and stopped == 247)
	return dict(comparisons=(pair.counts-before).total(), complete_grids=full, stopped_before_patterns=stopped,
		word_blocks=full+stopped)
