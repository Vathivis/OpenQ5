"""Replay both stock mode wrappers with explicit caller stack bytes."""
from itertools import product
from pathlib import Path
from struct import pack, unpack

from machine import DATA, FLASH, SP, SRAM, require
from thermal_pin_gaps import BASE, CLOCK, MODES, PORTS, reject
from thermal_sensor_gaps import REGISTERS, TRACE, returned, trace_machine

UNKNOWN = (7, 8, 0x7f, 0x80, 0xff, 0x100, 0x101, 0x80000000, 0xffffffff)
SEEDS = (0, 0x047f, 0x1080, 0x10ff, 0x1003, 0x11a5, 0x1cff, 0x28ff, 0x4880, 0x8000, 0x90fe, 0xffff)


def run_mode(pair, fixture, name, pin, mode, residue):
	stock, safe = pair.machines
	port, mask, clock = unpack("<3I", stock.cpu.mem_read(BASE+24*pin, 12))
	bit = mask.bit_length()-1
	control = port+(4 if bit >= 8 else 0)
	value = (0x41720000+mode*0x8c4f+residue*0x10001) & 0xffffffff
	initial = (0x8137256e ^ (pin*0x1420c85) ^ (mode << 11)) & 0xffffffff
	masked = (mask ^ residue) & 1
	pair.write(CLOCK, initial)
	pair.write(control, value)
	stock.write(SP-22, residue, 2)
	# Exercise the actual stock wrappers and both lower-level calls.
	stock.run(FLASH+pair.offsets[name], (pin, mode), REGISTERS, 0, 800, masked)
	returned(stock.cpu, masked)
	require(stock.read(SP-24) == residue << 16 | mask)
	m, pc = fixture
	m.write(TRACE, b"\x7e"*8)
	m.run(pc, (bit, value, residue, TRACE), REGISTERS, 0, 200, masked)
	require(not m.events)
	changed, pull = unpack("<II", m.cpu.mem_read(TRACE, 8))
	expected = [("read", CLOCK, 4, initial), ("write", CLOCK, 4, initial | clock), ("read", control, 4, value)]
	if pull:
		require(pull in (0x10, 0x14))
		expected.append(("write", port+pull, 4, mask))
	expected.append(("write", control, 4, changed))
	require(stock.events == expected, name, pin, mode, hex(residue), stock.events, expected)

	# Independently verify the safe wrapper without the two original stack
	# inputs. It must not enable the clock, issue a pull or write a port.
	reject(pair, name, pin, mode, masked)
	require(safe.read(CLOCK) == initial and safe.read(control) == value)


def sweep(pair, inputs):
	pair.reset()
	fixture = trace_machine(Path(__file__).with_name("thermal_mode_trace.c"), "openq5_retained_mode_trace")
	count = 0
	for args in inputs:
		run_mode(pair, fixture, *args)
		count += 1
	for m in pair.machines:
		require(m.cpu.mem_read(SRAM, DATA) == bytes(DATA))
	pair.reset()
	return count


def valid_speeds(pair):
	# A connected caller always passes 3 for driven pins. The other
	# supported directions ignore speed, including stale high bits.
	descriptor = SRAM+0x100
	for bit, mode in product(range(16), (0, 4, 0x28, 0x48, 0x10, 0x18, 0x1c)):
		for speed in ((1, 2, 3) if mode & 0x10 else (0, 3, 0x80, 0xff)):
			pair.write(PORTS, bytes.fromhex("21436587a9cbed0f"))
			pair.write(descriptor, pack("<HBB", 1 << bit, speed, mode))
			pair.call("gpio_configure", PORTS, descriptor, masked=bit & 1)
	pair.reset()


def diagnose_speed(pair):
	# Standalone investigation of the low-level helper. This is not a
	# caller of either mode wrapper. Do not add it to matching counts.
	pair.reset()
	descriptor = SRAM+0x100
	differences = []
	for bit, speed, mode in product(range(16), (0x80, 0x81, 0xfe, 0xff), (0x10, 0x18, 0x1c)):
		control = PORTS+4*(bit//8)
		pair.write(control, 0)
		pair.write(descriptor, pack("<HBB", 1 << bit, speed, mode))
		stock, safe = pair.machines
		for m, address in ((stock, FLASH+0x2a85c), (safe, pair.entries["q5_gpio_configure"])):
			m.run(address, (PORTS, descriptor), REGISTERS, 0, 500, bit & 1)
		signed = ((speed-256 | (mode & 15)) << (4*(bit%8))) & 0xffffffff
		require(stock.events == [("read", control, 4, 0), ("write", control, 4, signed)])
		if stock.events != safe.events:
			differences.append((bit, speed, mode, signed, tuple(safe.events)))
	pair.reset()
	return differences


def verify(pair):
	count = sweep(pair, product(MODES, range(89), UNKNOWN, SEEDS))
	require(count == 19224)
	valid_speeds(pair)
	return count


def verify_extended(pair):
	# Exercise every unknown byte mode on every connected pin and each
	# possible speed/mode residue on both wrapper paths.
	all_modes = ((name, pin, mode, (pin*701+mode*323) & 0xffff)
		for name, pin, mode in product(MODES, range(89), range(7, 256)))
	residues = ((name, (i*37) % 89, UNKNOWN[i%len(UNKNOWN)], i)
		for name in MODES for i in range(65536))
	count = sweep(pair, all_modes)+sweep(pair, residues)
	require(count == 175394)
	print("Unsupported GPIO mode observations", count, flush=True)
	return count
