"""Run seven alternate thermal entries to their first stop, independently of C totals."""
from hashlib import sha256
from itertools import product
from struct import unpack_from

import unicorn as uc
from unicorn import arm_const as arm

from machine import DATA, EXIT, FLASH, Machine, REGS, SP, SRAM, require
from thermal_data_layout import CURVES, END, FIRST, GLYPHS, LENGTHS, PINS
from thermal_pin_font import FONT
from thermal_pin_gaps import CLOCK, INPUTS, MODES, OUTPUTS
from thermal_sensor_gaps import HALFWORDS, INIT_TEMP, observe_unmapped, returned, start, stop
from thermal_sensor_test import ABSENT, BED, CHANNELS, FILTERED

REFERENCE = "314c2378fa0d2f58d1b3a23b03b08d7e294f37da782aef3e93a8e9d3849a5173"
ENTRIES = {
	"q5_pin_mode": (0x0f344, 0x0f344),
	"q5_pin_write": (0x0f3c2, 0x0f3c2),
	"q5_pin_read": (0x0f3e2, 0x0f3e2),
	"q5_output_mode": (0x381c0, 0x3823c),
	"q5_write_output": (0x3823c, 0x382b8),
	"q5_read_input": (0x3825a, 0x382d6),
	"q5_read_temperature": (0x30154, 0x301d0),
}
CODE_SHIFT = 0x7c
DATA_SHIFT = 0xa0


class BoundaryMachine(Machine):
	# The only emulated device transaction expected in these tests is
	# the valid RCC read and write. Never supply data for another device.
	def port_read(self, cpu, offset, size, base):
		require((base+offset, size) == (CLOCK, 4))
		return super().port_read(cpu, offset, size, base)

	def port_write(self, cpu, offset, size, value, base):
		require((base+offset, size) == (CLOCK, 4))
		super().port_write(cpu, offset, size, value, base)


def read_reference(directory):
	path = directory / "OpenQ5-stock-references" / "GitHub-Robin_nano.bin"
	raw = bytearray(path.read_bytes())
	require(len(raw) == 472204 and sha256(raw).hexdigest() == REFERENCE)
	raw[:FIRST] = bytes(FIRST)
	return bytes(raw)


def locations(base, other):
	require(not any(other[:FIRST]))
	for first, size in ((PINS, 89*24), (GLYPHS, 95*8), (CURVES, END-CURVES)):
		data = base[first:first+size]
		require(other.find(data, FIRST) == first+DATA_SHIFT)
		require(other.find(data, first+DATA_SHIFT+1) == -1)
	for at in (0xf46c, 0x38278+CODE_SHIFT):
		require(unpack_from("<I", other, at)[0] == FLASH+PINS+DATA_SHIFT)
	bitmap = FLASH+GLYPHS+DATA_SHIFT
	desc = unpack_from("<I", other, FONT+DATA_SHIFT+24)[0]
	require(desc == FLASH+0x705bc+DATA_SHIFT)
	fields = unpack_from("<IIIHHBBBx", other, desc-FLASH)
	require(fields == (bitmap, bitmap, FLASH+0x705b4+DATA_SHIFT, 32, 126, 6, 6, 1))
	require(unpack_from("<III", other, bitmap-FLASH) == (0, 0, 0x20202020))
	require(unpack_from("<14B", other, 0x3058c+CODE_SHIFT) == LENGTHS)
	pointers = unpack_from("<14I", other, 0x30554+CODE_SHIFT)
	cursor = FLASH+CURVES+DATA_SHIFT
	for pointer, length in zip(pointers, LENGTHS, strict=True):
		require(pointer == (cursor if length else 0))
		cursor += 4*length
	require(cursor == FLASH+END+DATA_SHIFT)


def cold(m):
	m.write(SRAM, bytes(65536))
	m.write(CLOCK, 0)
	return m.cpu


def sensor(m, alt, hits, kind, channels, sample):
	u = cold(m)
	slot = (kind+sample+channels) % 3
	previous = sample ^ 0xaa55
	m.write(BED+1, bytes([kind, slot]))
	m.write(BED+4, previous, 2)
	m.write(BED+8, INIT_TEMP)
	m.write(CHANNELS, channels, 1)
	m.write(FILTERED+2*slot, sample, 2)
	expected = bytearray(u.mem_read(SRAM, DATA))
	half = previous if not channels else (4092-sample if kind < 50 else sample) & 0xffff
	expected[BED-SRAM+4:BED-SRAM+6] = half.to_bytes(2, "little")
	mask = sample & 1
	start(m, (BED,), mask)
	offset = (0x30396 if kind < 50 else 0x30428) + alt*CODE_SHIFT
	entry = ENTRIES["q5_read_temperature"][alt]
	require(stop(u, FLASH+entry, uc.UC_ERR_READ_UNMAPPED) == FLASH+offset)
	require(hits == [(offset, uc.UC_MEM_READ_UNMAPPED, 0, 2, 0)])
	hits.clear()
	require(u.reg_read(REGS[2]) == 0 and u.reg_read(REGS[6]) == BED)
	require(u.reg_read(arm.UC_ARM_REG_PRIMASK) == mask and not m.events)
	require(u.mem_read(SRAM, DATA) == expected and m.read(BED+8) == INIT_TEMP)
	return half


def pin(m, alt, hits, name, value, seed):
	u = cold(m)
	m.write(CLOCK, seed)
	m.write(SP-22, (seed ^ 0x1080) & 0xffff, 2)
	mask = (seed ^ value) & 1
	start(m, (89, value), mask)
	pc = FLASH+ENTRIES[name][alt]
	if name in MODES:
		u.emu_start(pc | 1, EXIT, count=500)
		returned(u, mask)
		require(not hits and not m.read(SP-24, 2))
		require(m.events == [("read", CLOCK, 4, seed), ("write", CLOCK, 4, seed | 0x20202020)])
	else:
		if name in INPUTS:
			at = 0x2ab1a+alt*CODE_SHIFT
			address, op, error = 8, uc.UC_MEM_READ_UNMAPPED, uc.UC_ERR_READ_UNMAPPED
		else:
			at = (0xf3da if name == OUTPUTS[0] else 0x38252+alt*CODE_SHIFT)+(0 if value == 1 else 4)
			address = 16 if value == 1 else 20
			op, error = uc.UC_MEM_WRITE_UNMAPPED, uc.UC_ERR_WRITE_UNMAPPED
		require(stop(u, pc, error) == FLASH+at)
		require(hits == [(at, op, address, 4, 0)] and not m.events)
		hits.clear()
		require(u.reg_read(REGS[0]) == u.reg_read(REGS[1]) == 0)
	require(u.reg_read(arm.UC_ARM_REG_PRIMASK) == mask and u.mem_read(SRAM, DATA) == bytes(DATA))
	return tuple(m.events)


def boundaries(raw, alt):
	m = BoundaryMachine({FLASH+FIRST: raw[FIRST:]}, {})
	samples, clocks, accesses = [], [], []
	with observe_unmapped(m.cpu) as hits:
		for args in product(ABSENT, (0, 1, 3), HALFWORDS):
			samples.append(sensor(m, alt, hits, *args))
		seeds = (0, 0x047f, 0x80000000, 0xffffffff)
		for args in product(MODES, (*range(8), 0xff, 0x100, 0xffffffff), seeds):
			clocks.append(pin(m, alt, hits, *args))
		for name in INPUTS+OUTPUTS:
			values = (0,) if name in INPUTS else (0, 1, 2, 0x101, 0xffffffff)
			for value, seed in product(values, seeds):
				accesses.append(pin(m, alt, hits, name, value, seed))
		require(not hits)
	require((len(samples), len(clocks), len(accesses)) == (216, 88, 48))
	return samples, clocks, accesses


def verify_reference(index, raw, directory):
	return compare_boundaries(index, bytes(FIRST)+raw[FIRST:], read_reference(directory))


def compare_boundaries(index, raw, other):
	require(not any(raw[:FIRST]) and not any(other[:FIRST]))
	rows = {"q5_"+f["name"]: f["entry"] for f in index["functions"] if f["name"]}
	require(all(rows[name] == offsets[0] for name, offsets in ENTRIES.items()))
	locations(raw, other)
	original = boundaries(raw, 0)
	require(boundaries(other, 1) == original)
	return dict(sensor_stops=len(original[0]), clock_returns=len(original[1]), io_stops=len(original[2]))
