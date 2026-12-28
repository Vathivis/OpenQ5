"""Exercise startup record sizes, base selection, split copies and the stock RAM image."""
from itertools import product
from random import Random
from struct import pack

import unicorn as uc
from unicorn import arm_const as arm

from machine import FLASH, REGS, SRAM, require
from startup_test import constructor_boundary
from terminal import compare_stop

STREAM = SRAM+0x1000
TABLE = SRAM+0x2000
INPUT = SRAM+0x3000
OUTPUT = SRAM+0x6000
BASE = SRAM+0x400
INITIAL = SRAM+0xd000


def words(*items):
	return pack("<"+"I"*len(items), *(x & 0xffffffff for x in items))


def clear(pair, rng):
	for count in range(10):
		for relative in (0, 1):
			before = bytearray(rng.randbytes(2048))
			pair.write(OUTPUT, bytes(before))
			record = []
			for i in range(count):
				size = 4*rng.randint(1, 100)
				start = 4*rng.randrange((len(before)-size)//4)
				tag = int(bool((i+relative) & 1))
				record.extend((size, OUTPUT+start-tag*BASE+tag))
				before[start:start+size] = bytes(size)
			pair.write(TABLE, words(*record, 0, 0x12345678))
			end = pair.call("clear_regions", TABLE, BASE, results=1, static_base=BASE)
			require(end == TABLE+len(record)*4+4)
			require(pair.original.cpu.mem_read(OUTPUT, len(before)) == before)


def stream(pair, rng):
	# A zero length descriptor must not consume input or produce a write.
	for backward, relative in product((False, True), (0, 1, 255)):
		buffer = INPUT if not backward else STREAM-512
		data = rng.randbytes(55)
		pair.write(buffer, data)
		pair.write(TABLE, words(0, 0, buffer-TABLE-8, 24, 0, 0, buffer+24-TABLE-24, 31))
		pair.write(STREAM, words(TABLE, TABLE+32, 0, 0, 0))
		for byte in data:
			require(pair.call("initial_byte", STREAM, results=1) == byte)
		require(pair.original.read(STREAM) == TABLE+32)
		base = BASE if relative else 0
		pair.write(TABLE, words(0, 0, OUTPUT+100-base, 24, 0, 0, OUTPUT-base, 31))
		pair.write(STREAM, words(TABLE, TABLE+32, 0, 0, relative))
		for byte in data:
			pair.call("initial_store", STREAM, 0x7700 | byte, BASE, static_base=BASE)
		require(pair.original.cpu.mem_read(OUTPUT+100, 24) == data[:24])
		require(pair.original.cpu.mem_read(OUTPUT, 31) == data[24:])


def encode(literals, distance=0, match=0):
	count = len(literals)
	size = match-2 if match else 0
	high = min(distance >> 8, 3)
	control = (min(size, 15) << 4) | (high << 2) | (count+1 if count <= 2 else 0)
	return (bytes([control]) + (bytes([count-2]) if count > 2 else b"") +
		(bytes([size-15]) if size >= 15 else b"") + literals +
		(bytes([distance & 255]) if match else b"") + (bytes([distance >> 8]) if high == 3 else b""))


def expand(pair, encoded, expected, split, relative=False):
	# Build the descriptors independently. Reverse the physical order of the
	# output ranges so a single forward copy cannot pass split cases.
	sources = []
	destinations = []
	base = BASE if relative else 0
	if split:
		n = len(encoded)//2
		m = min(len(expected), split)
		sources = [(INPUT, 0), (INPUT+1024, n), (INPUT+64, len(encoded)-n)]
		destinations = [(OUTPUT+2048, m), (OUTPUT+1800, 0), (OUTPUT, len(expected)-m)]
	else:
		sources = [(INPUT, len(encoded))]
		destinations = [(OUTPUT, len(expected))] if expected else []
	record = [2*len(sources), 2*len(destinations)+int(relative)]
	for address, length in sources:
		record.extend((address-TABLE-4*len(record), length))
		if length:
			pair.write(address, encoded[:length])
			encoded = encoded[length:]
	for address, length in destinations:
		record.extend((address-base, length))
		pair.write(address-1, bytes([0xcd])*(length+2))
	pair.write(TABLE, words(*record))
	end = pair.call("expand_regions", TABLE, BASE, results=1, static_base=BASE)
	require(end == TABLE+4*len(record))
	for address, length in destinations:
		require(pair.original.cpu.mem_read(address-1, length+2) == b"\xcd"+expected[:length]+b"\xcd")
		expected = expected[length:]
	require(not encoded and not expected)


def patterns(pair, rng):
	expand(pair, b"", b"", 0)
	for length in (1, 2, 3, 5, 11, 42, 256, 257):
		data = rng.randbytes(length)
		for relative in (False, True):
			expand(pair, encode(data), data, 0, relative)
			if length > 1:
				expand(pair, encode(data), data, 1, relative)
	for distance, match in product((1, 2, 3, 16, 255, 256, 505, 512, 768, 991), (3, 4, 16, 17, 18, 272)):
		data = rng.randbytes(distance)
		encoded = b"".join(encode(data[i:i+200]) for i in range(0, distance, 200))
		encoded += encode(b"", distance, match)
		expected = bytes(data[i % distance] for i in range(distance+match))
		expand(pair, encoded, expected, 0)
		expand(pair, encoded, expected, min(distance, 2))
		expand(pair, encoded, expected, distance+1)
	for length in (1, 2, 3, 12, 16, 255):
		data = rng.randbytes(length)
		for size in (3, 16, 17, 271):
			expand(pair, encode(data, 1, size), data+data[-1:]*size, 0, True)


def init_data(pair, rng):
	# Plain compiler data only, read as data in SRAM on the second machine.
	# There are two untouched alignment bytes between .data and .bss.
	stock = pair.original
	record = FLASH+0x72f74
	location = record+8+stock.read(record+8)
	size = stock.read(record+12)
	require((location, size) == (FLASH+0x731fc, 0x216))
	require((stock.read(record+16), stock.read(record+20)) == (SRAM, 0x28b6))
	initial = bytes(stock.cpu.mem_read(location, size))
	for ram in (bytes(65536), bytes([255])*65536, rng.randbytes(65536)):
		pair.reset(ram)
		pair.write(INITIAL, initial)
		pair.write(INITIAL+0x300, words(2, 2, -0x308, size, SRAM, 0x28b6))
		end = pair.call("expand_regions", INITIAL+0x300, 0, results=1, limit=500000)
		require(end == INITIAL+0x318)
		data = bytes(stock.cpu.mem_read(SRAM, 0x28b6))
		require(stock.cpu.mem_read(SRAM+0x28b6, 8) == ram[0x28b6:0x28be])

		def constructors(m, next_record, *_):
			if m is stock:
				require(next_record == FLASH+0x72f90)
			m.events.append(("constructors",))
			return FLASH+0x72f90

		pair.reset(ram)
		pair.write(INITIAL, initial)
		with pair.intercept("startup_constructors"):
			pair.mock("startup_constructors", constructors)
			pair.call("load_runtime", INITIAL, limit=600000)
		require(stock.events == [("constructors",)])
		require(stock.cpu.mem_read(SRAM, 0x28b6) == data)
		require(stock.cpu.mem_read(SRAM+0x28b6, 2) == ram[0x28b6:0x28b8])
		require(stock.cpu.mem_read(SRAM+0x28b8, 0xa5d4) == bytes(0xa5d4))
		require(stock.cpu.mem_read(SRAM+0xce8c, 16) == ram[0xce8c:0xce9c])

		# Follow the real record dispatch into both known constructors.
		pair.reset(ram)
		pair.write(INITIAL, initial)
		with constructor_boundary(pair, extra_frame=8) as hits:
			pair.call("load_runtime", INITIAL, limit=600000)
			require(hits == [0x730f0, 0x730f4, 0x730f8])

		# No compressed data or stock table on the second machine.
		pair.reset(ram)
		with constructor_boundary(pair, extra_frame=8) as hits:
			pair.call("load_runtime", 0, limit=600000)
			require(hits == [0x730f0, 0x730f4, 0x730f8])
		for m in pair.machines:
			require(m.cpu.mem_read(SRAM, 0x28b6) == data)
			require(m.cpu.mem_read(SRAM+0x28b6, 2) == ram[0x28b6:0x28b8])


def debugger(m, entry, handles):
	def breakpoint(cpu, number, data):
		pc = cpu.reg_read(arm.UC_ARM_REG_PC)
		require(number == 7 and m.read(pc, 2) == 0xbeab, "Expected BKPT", number, hex(pc))
		m.events.append(("exit", cpu.reg_read(REGS[0]), cpu.reg_read(REGS[1])))
		if len(m.events) == 3:
			cpu.emu_stop()
		else:
			cpu.reg_write(REGS[0], 0x1234)
			cpu.reg_write(arm.UC_ARM_REG_PC, (pc+2) | 1)

	def check():
		require(m.events == [("exit", 0x18, 0x20026)]*3, m.events)

	handles.append(m.cpu.hook_add(uc.UC_HOOK_INTR, breakpoint))
	return check


def exits(pair):
	for masked in (0, 1):
		for status in (0, 1, 2, 0xffffffff, 0x80000000):
			for name in ("application_exit", "runtime_exit"):
				compare_stop(pair, name, (status,), debugger, masked)
		compare_stop(pair, "startup_error", (), debugger, masked)
		pair.write(STREAM, words(TABLE, TABLE, 0, 0, 0))
		compare_stop(pair, "initial_store", (STREAM, 42, 0), debugger, masked)
		# A literal crosses the end of the last destination.
		pair.write(TABLE, words(2, 2, INPUT-TABLE-8, 3, OUTPUT, 1))
		pair.write(INPUT, bytes([3, 0x36, 0x45]))
		pair.write(OUTPUT, 0)
		compare_stop(pair, "expand_regions", (TABLE, 0), debugger, masked)
		require(pair.original.read(OUTPUT) == 0x36)


def verify(pair):
	rng = Random(0x724e6)
	pair.reset(rng.randbytes(65536))
	clear(pair, rng)
	stream(pair, rng)
	patterns(pair, rng)
	init_data(pair, rng)
	exits(pair)
