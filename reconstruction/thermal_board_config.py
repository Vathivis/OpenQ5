"""Cross-check archived setting names, live defaults, retained cells and PID records.

These checks start with an independently supplied service response. They do
not implement, infer or call the original missing line reader.
"""
from pathlib import Path
import re
from struct import pack
from typing import NamedTuple

from machine import FLASH, require
from thermal_board_pid import Record
from thermal_board_test import ThermalBoard, Trial, h

REFERENCE = Path(__file__).with_name("thermal_board_config.tsv")
UI = 0x2000a22c
MIRROR = 0x20009a28
RAM = 0x20000000


class Field(NamedTuple):
	key: str
	literal: int | None       # File offset of the ">key" string
	ui: int                   # Offset relative to UI, also used before the reader
	cell: int | None          # Versioned settings restore at 0x3d8f8
	kind: str                 # Little-endian B, b, I, i or f. See also cap below.
	unit: str
	default: float
	profile: float
	sample: float             # Deliberately distinct test value
	live: int | None = None   # Downstream copy in RAM
	epr: int | None = None    # Secondary printer settings record

	def packed(self, value, *, storage=False, restored=False):
		if self.kind == "cap":
			# STORE_INTEGER restores integer bits into a float field.
			return pack("<I", int(value)) if storage or restored else pack("<f", value)
		return pack("<"+self.kind, value)


def heater(index):
	tool = h.FIRST+0x9c*index
	pid = 0x31c+20*index
	nv = 200+100*index
	manager = 0x329+index
	limits = 0x32b if index else 0x31a
	prefix = f"EXT{index}_"
	yield Field(prefix+"HEAT_MANAGER", 0x6e198+20*index, manager, 0x770+4*index,
		"B", "mode", 3, 1, index+1, tool+3, nv+16)
	for i, (name, default, sample) in enumerate(zip("PID", (24, 0.88, 80),
			(17.25+index, 0.375+index, 68.5+index))):
		yield Field(prefix+"PID_"+name, 0x6e150+36*index+12*i, pid+4*i, 0x748+24*index+4*i,
			"f", "gain", default, default, sample, tool+0x1c+4*i, nv+18+4*i)
	# The supplied file has these names, but the mapped application does
	# not. Exercise the consumer and the low EPR cell only.
	for i, (suffix, default, sample, at) in enumerate((("MAX", 230, 213, 17), ("MIN", 40, 35, 45))):
		yield Field(prefix+"PID_INTEGRAL_DRIVE_"+suffix, None, limits+i, None,
			"B", "PWM", default, default, sample+index, tool+0x18+i, nv+at)


FIELDS = (
	Field("NUM_EXTRUDER", 0x6d9ac, 0x290, 0x698, "B", "count", 1, 1, 2),
	Field("HAVE_HEATED_BED", 0x6d9bc, 0x291, 0x69c, "B", "flag", 1, 1, 1),
	Field("EXT0_TEMPSENSOR_TYPE", 0x6d6a8, 0x221, 0x670, "B", "type", 1, 1, 2, h.FIRST+1),
	Field("EXT1_TEMPSENSOR_TYPE", 0x6d6c0, 0x222, 0x674, "B", "type", 1, 1, 3, h.FIRST+0x9d),
	Field("HEATED_BED_SENSOR_TYPE", 0x6d6d8, 0x223, 0x678, "B", "type", 1, 1, 8, h.BED+1),
	Field("MIN_EXTRUDER_TEMP", 0x6d920, 0x27c, 0x68c, "f", "C", 150, 175, 177),
	Field("MAX_EXTRUDER_TEMP", 0x6d934, 0x280, 0x690, "f", "C", 275, 275, 270),
	Field("MAX_HEATED_BED_TEMP", 0x6d948, 0x284, 0x694, "f", "C", 150, 110, 108),
	Field("cfg_ui_set_maxtemp", 0x6d960, 0x288, 0x60c, "cap", "C", 260, 260, 258),
	Field("cfg_ui_set_heated_bed_temp", 0x6d974, 0x28c, 0x610, "cap", "C", 120, 100, 99),
	Field("cfg_filament_load_length", 0x6e040, 0x0a8, 0x628, "I", "mm", 100, 600, 101),
	Field("cfg_filament_load_speed", 0x6e05c, 0x0a0, 0x62c, "I", "mm/min", 1000, 800, 720),
	Field("cfg_filament_load_limit_temperature", 0x6e078, 0x0b0, 0x630, "I", "C", 200, 190, 197),
	Field("cfg_filament_unload_length", 0x6e0a0, 0x0ac, 0x798, "I", "mm", 100, 600, 151),
	Field("cfg_filament_unload_speed", 0x6e0bc, 0x0a4, 0x79c, "I", "mm/min", 1000, 800, 900),
	Field("cfg_filament_unload_limit_temperature", 0x6e0d8, 0x0b4, 0x7a0, "I", "C", 200, 190, 198),
	*heater(0), *heater(1),
)


def check_values(directory, fields):
	from sd_profile import read_config

	values = {}
	for line in read_config(directory).splitlines():
		if line.startswith(b">"):
			key, value = re.split(rb"[:\s]+", line[1:].partition(b"#")[0].strip(), maxsplit=1)
			values.setdefault(key.decode("ascii"), []).append(value)
	for field in fields:
		require([float(x) for x in values[field.key]] == [field.profile], field.key)


def check_profile(directory):
	check_values(directory, FIELDS)


def check_names(raw, fields):
	if raw is None:
		return
	for field in fields:
		name = b">"+field.key.encode()+b"\0"
		if field.literal is None:
			require(name[:-1] not in raw[0x8000:], field.key)
		else:
			at = field.literal
			require(at >= 0x8000 and raw[at:at+len(name)] == name, field.key, hex(at))


def match(data, address, expected, key, base=0):
	at = address-base
	actual = data[at:at+len(expected)]
	require(actual == expected, key, hex(address), expected.hex(), actual.hex())


class SettingsBoard(ThermalBoard):
	def configuration(self):
		# Save the real default or restore result before any input. A
		# scripted service supplies only the indicated RAM changes.
		self.pre_reader = bytes(self.u.mem_read(UI, 0x378))
		self.pre_store = bytes(self.u.mem_read(MIRROR, 2048))
		for pos, data in self.updates:
			self.m.write(UI+pos, data)

	def capture(self, cpu, pc, width, user):
		self.before_load = bytes(cpu.mem_read(RAM, 0xce8c))


class SettingsRecord(Record):
	def boot(self, label, image=bytes(2048), updates=(), fill=0x5a, delta=False):
		sections, entries, raw, offsets = self.arguments
		boards = [SettingsBoard(sections, entries, image, delta)]
		if raw is not None:
			stock = {key: FLASH+pos for key, pos in offsets.items()}
			boards.insert(0, SettingsBoard(None, stock, image, delta, raw))
		for unit in boards:
			unit.updates = updates
			unit.at(unit.entries["q5_settings_init"], unit.capture)
			unit.start(fill)
		trial = Trial(boards, self.rows, f"0\t{label}")
		self.trials.append(trial)
		for unit in boards:
			require(unit.pre_reader == trial.unit.pre_reader and unit.pre_store == trial.unit.pre_store)
			require(unit.before_load == trial.unit.before_load)
		return trial


def stored(image, fields, values):
	result = bytearray(image)
	for field in fields:
		if field.cell is None:
			continue
		packed = field.packed(values[field.key], storage=True)
		result[field.cell:field.cell+len(packed)] = packed
	return bytes(result)


def before_reader(t, fields, values, restored):
	for field in fields:
		value = values[field.key] if field.cell is not None else field.default
		match(t.unit.pre_reader, field.ui, field.packed(value, restored=restored), field.key)
		if field.cell is not None:
			match(t.unit.pre_store, field.cell, field.packed(value, storage=True), field.key)


def live(t, configured, active, restored=False, initial=False):
	m = t.m
	for field in FIELDS:
		expected = field.packed(configured[field.key], restored=restored)
		match(bytes(m.cpu.mem_read(UI+field.ui, len(expected))), 0, expected, field.key)
		if field.live is None:
			continue
		if initial:
			match(t.unit.before_load, field.live, expected, field.key, RAM)
		runtime = field.packed(active[field.key] if field.epr else configured[field.key])
		require(m.cpu.mem_read(field.live, len(runtime)) == runtime, field.key, hex(field.live))
	for i, name in enumerate(("load", "unload")):
		length = configured[f"cfg_filament_{name}_length"]
		speed = configured[f"cfg_filament_{name}_speed"]
		require(m.read(UI+0xb8+4*i) == (120*length+speed)//(2*speed))
	require(m.read(h.DERIVED+0x34, 1) == 3 and not m.read(h.DUTY, 3))


def epr(t, values):
	response = t.send("M205")
	for field in FIELDS:
		if field.epr is None:
			continue
		value = values[field.key]
		match(t.unit.eeprom, field.epr, field.packed(value), field.key)
		number = f"3 {field.epr} {value:.4f}" if field.kind == "f" else f"0 {field.epr} {value}"
		name = int(field.key[3])+1
		require(f"EPR:{number} Extr.{name} ".encode() in response, field.key)


def limits(t, hot, bed):
	# Check the clamp before any PWM service. The UI limits are different.
	for i in (0, 1):
		require(t.send(f"M104 S285 T{i}") == f"TargetExtr{i}:{hot}\r\n".encode())
	require(t.send("M140 S120") == f"TargetBed:{bed}\r\n".encode())
	expected = (f"T:0.00 /{hot} B:0.00 /{bed} B@:0 @:0 "
		f"T0:0.00 /{hot} @0:0 T1:0.00 /{hot} @1:0\r\n")
	require(t.send("M105") == expected.encode())
	require(not t.m.read(h.DUTY, 3))
	for i in (1, 0):
		require(t.send(f"M104 S0 T{i}") == f"TargetExtr{i}:0\r\n".encode())
	require(t.send("M140 S0") == b"TargetBed:0\r\n")


def verify(sections, entries, raw=None, offsets=None, update=False):
	check_names(raw, FIELDS)
	record = SettingsRecord(sections, entries, raw, offsets)
	defaults = {f.key: f.default for f in FIELDS}
	probe = {f.key: f.sample for f in FIELDS}
	changes = tuple((f.ui, f.packed(f.sample)) for f in FIELDS)
	t = record.boot("input", updates=changes)
	before_reader(t, FIELDS, defaults, False)
	live(t, probe, probe, initial=True)
	epr(t, probe)
	limits(t, 270, 108)
	# A simulated service which changes RAM alone leaves the versioned
	# cells at their original values, even after M500.
	t.send("M500")
	for f in FIELDS:
		if f.cell is not None:
			match(t.unit.eeprom, f.cell, f.packed(f.default, storage=True), f.key)

	# Change the versioned copy only. The valid EPR settings still take
	# precedence for both heater records, including the drive limits.
	saved = {f.key: f.profile if f.cell is not None else f.default for f in FIELDS}
	saved["NUM_EXTRUDER"] = 2
	saved["EXT1_HEAT_MANAGER"] = 3
	saved["EXT0_TEMPSENSOR_TYPE"] = 8
	saved["EXT1_TEMPSENSOR_TYPE"] = 2
	saved["HEATED_BED_SENSOR_TYPE"] = 3
	image = stored(t.unit.eeprom, FIELDS, saved)
	t = record.boot("restore", image, fill=0xff)
	require(t.unit.eeprom == image and not t.unit.calls["nv_write"])
	before_reader(t, FIELDS, saved, True)
	live(t, saved, probe, True, True)
	epr(t, probe)
	require(b"reset to defaults" in t.send("M502"))
	live(t, saved, saved, True)
	epr(t, probe)
	require(b"loaded from EEPROM" in t.send("M501"))
	live(t, saved, probe, True)
	epr(t, probe)
	limits(t, 275, 110)
	require(t.unit.eeprom == image)
	t = record.boot("one sensor", updates=((0x291, b"\0"),))
	before_reader(t, FIELDS, defaults, False)
	require(t.m.read(h.DERIVED+0x14, 1) == t.m.read(h.DERIVED+0x34, 1) == 1)
	require(not t.send("M140 S50") and t.send("M105") == b"T:0.00 /0 @:0\r\n")
	require(not t.m.read(h.BED+12) and not t.m.read(h.DUTY, 2))
	return record.finish(REFERENCE, update)


def self_test(sections, entries):
	return verify(sections, entries)
