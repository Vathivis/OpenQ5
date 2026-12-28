"""Verify isolated OpenQ5 input fields without any mapped code or data."""
from io import BytesIO

from elftools.elf.elffile import ELFFile
from unicorn import arm_const as arm

import build
from machine import DATA, Machine, SRAM, difference, require
import thermal_board_axes as axes
import thermal_board_config as thermal
import thermal_board_endstops as stops
import thermal_board_geometry as geometry
import thermal_board_motors as motors
import thermal_board_offsets as offsets
import thermal_board_power as power
from thermal_board_serial import WIFI

LINE = SRAM+0x4800
REGISTERS = [0x94600000+i*0x41 for i in range(13)]
TAIL = (*geometry.FIELDS[-2:], *(f for f in motors.FIELDS if f.key.startswith("FEATURE_TWO_")),
	*power.FIELDS[2:], *offsets.FIELDS)
MAPPED = (*thermal.FIELDS, *axes.FIELDS, *geometry.FIELDS, *stops.FIELDS, *motors.FIELDS, *power.FIELDS, WIFI)
FIELDS = tuple(f for f in MAPPED if f not in TAIL)


def entry(name):
	elf = ELFFile(BytesIO((build.OUT/build.SERVICE_MAIN.with_suffix(".elf").name).read_bytes()))
	return build.symbols(elf)[name] & ~1


class Lines:
	def __init__(self, sections, entries):
		self.machine = Machine(sections, {})
		# The decimal parser uses the locale pointer in initialized RAM.
		self.machine.run(entries["q5_load_runtime"], (0,), REGISTERS, 0, 1000000, 0)
		self.cold = bytes(self.machine.cpu.mem_read(SRAM, DATA))
		self.machine.run(entries["q5_locale_init"], (), REGISTERS, 0, 10000, 0)
		self.initial = bytes(self.machine.cpu.mem_read(SRAM, DATA))
		require(self.initial != self.cold)
		self.pc = entry("openq5_apply_setting")
		self.total = self.accepted = 0

	def apply(self, line, field=None, value=None, *, error=0, cold=False):
		m = self.machine
		fill = 0x5a if self.total & 1 else 0xa5
		expected = bytearray(self.initial)
		at = thermal.UI-SRAM
		expected[at:at+0x400] = bytes([fill])*0x400
		at = LINE-SRAM
		require(len(line) < 1024)
		expected[at:at+1024] = line.ljust(1024, b"\0")
		m.write(SRAM, bytes(expected))
		if cold:
			m.write(SRAM+0x25e0, self.cold[0x25e0:0x2628])
		if error:
			expected[0x28b0:0x28b4] = error.to_bytes(4, "little")
		if field is not None:
			data = field.packed(value)
			at = thermal.UI+field.ui-SRAM
			if expected[at:at+len(data)] == data:
				m.write(SRAM+at, data[0]^255, 1)
			expected[at:at+len(data)] = data
			self.accepted += 1
		masked = self.total & 1
		m.run(self.pc, (LINE,), REGISTERS, 0, 1000000, masked)
		got = m.cpu.mem_read(SRAM, DATA)
		if expected != got:
			index, want, seen = difference(expected, got)
			raise AssertionError(line[:80], hex(SRAM+index), hex(want), hex(seen))
		require(not m.events and m.cpu.reg_read(arm.UC_ARM_REG_PRIMASK) == masked)
		self.total += 1


def inputs(cases, field):
	prefix = b">"+field.key.encode()
	for delimiter, tail in ((b" ", b"\r\n"), (b"\t", b"# comment"), (b":", b""),
			(b"\t :\t", b" \t # value\n")):
		cases.apply(prefix+delimiter+str(field.sample).encode()+tail, field, field.sample)
	for line in (b" "+prefix+b" 1", b"#"+prefix+b" 1", prefix.swapcase()+b" 1", prefix[:-1]+b":1",
			prefix+b"_extra 1", prefix+b"=1", prefix+b"1", prefix+b":", prefix+b" ::1",
			prefix+b" #1", prefix+b" \t +", prefix+b" 1 2", prefix+b":1mm", prefix+b" 0_1"):
		cases.apply(line)
	values = {"B": ("0", "+001", "127", "128", "255"),
		"b": ("-128", "-01", "0", "+001", "127"),
		"I": ("0", "+0001", "2147483647", "2147483648", "4294967295")}
	rejected = {"B": ("-1", "-0", "256", "4294967295", "1.0", "0xff"),
		"b": ("-129", "128", "2147483647", "-2147483648", "1.0", "0xff"),
		"I": ("-1", "-0", "0x12", "1.0", "1e2", "+ 1")}
	if field.kind in values:
		for text in values[field.kind]:
			cases.apply(prefix+b":"+text.encode(), field, int(text))
		for text in rejected[field.kind]:
			cases.apply(prefix+b":"+text.encode())
		for text in ("4294967296", "0004294967297", "9"*600):
			cases.apply(prefix+b" "+text.encode(), error=34)
	else:
		require(field.kind in ("f", "cap"))
		for text in ("-0.0", ".5", "1.", "-13.375", "+1.25e+2", "1.e2", "3.4028235e38",
				"1.4e-45", "1e-50", "-1e-50"):
			cases.apply(prefix+b":"+text.encode(), field, float(text))
		for text in ("0x12", "0x1.8p+2"):
			cases.apply(prefix+b" "+text.encode(), field, float.fromhex(text))
		for text in ("+ 1", "1.2.3", "1e", "1e+", "1e40", "-1e40", "inf", "-Infinity", "nan", "nan(1)"):
			cases.apply(prefix+b":"+text.encode())
		for text in ("1e400", "1e-400"):
			cases.apply(prefix+b":"+text.encode(), error=34)


def supplied(cases, directory):
	import re
	from sd_profile import read_config

	table = {f.key.encode(): f for f in FIELDS}
	total = 0
	for line in read_config(directory).splitlines(keepends=True):
		key = re.split(rb"[:\s]+", line[1:], 1)[0] if line.startswith(b">") else None
		if key in table:
			field = table.pop(key)
			cases.apply(line, field, field.profile)
			total += 1
	require(not table, table)
	return total


def verify(sections, entries, directory=None):
	cases = Lines(sections, entries)
	# Exercise the first numeric call before initializing the locale explicitly.
	first = next(f for f in FIELDS if f.key == "MIN_EXTRUDER_TEMP")
	cases.apply(b">MIN_EXTRUDER_TEMP:175\n", first, 175, cold=True)
	require(len({f.key for f in FIELDS}) == len(FIELDS))
	for field in FIELDS:
		inputs(cases, field)
	for field in TAIL:
		cases.apply(f">{field.key} {field.sample}\r\n".encode())
	profile = supplied(cases, directory) if directory is not None else 0
	return dict(fields=len(FIELDS), profile=profile, accepted=cases.accepted, total=cases.total)
