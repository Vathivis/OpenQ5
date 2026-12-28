"""Identify both copies of the motion settings and the Delta Z-axis override."""
from pathlib import Path
from struct import pack

from machine import require
from thermal_board_config import (
	Field, SettingsRecord, RAM, UI, before_reader, check_names, check_values, match, stored,
)
from thermal_board_test import bits

REFERENCE = Path(__file__).with_name("thermal_board_axes.tsv")
MOTION = 0x20001f18
TOOLS = 0x20001324
GEOMETRY = Field("DRIVE_SYSTEM", 0x6d698, 0x220, 0x66c, "B", "code", 0, 3, 3)


def axes():
	# Name template, first literal, stride, UI and EPR offsets, motion
	# offset, units, defaults, supplied profile and three distinct samples.
	for name, literal, stride, ui, cell, dest, unit, default, profile, sample in (
		("{}AXIS_STEPS_PER_MM", 0x6d6f0, 20, 0x228, 3, 0x2c, "steps/mm",
			(78.74, 78.74, 400), 80, (81.25, 82.5, 83.75)),
		("MAX_FEEDRATE_{}", 0x6d754, 16, 0x23c, 15, 0xac, "mm/s",
			(200, 200, 20), 200, (161, 162, 163)),
		("MAX_ACCELERATION_UNITS_PER_SQ_SECOND_{}", 0x6d7ac, 40, 0x250, 51, 0x4c, "mm/s^2",
			(1000, 1000, 100), 1000, (711, 712, 713)),
		("MAX_TRAVEL_ACCELERATION_UNITS_PER_SQ_SECOND_{}", 0x6d854, 48, 0x264, 63, 0x5c,
			"mm/s^2", (1000, 1000, 100), 1000, (831, 832, 833)),
		("HOMING_FEEDRATE_{}", 0x6d8e4, 20, 0x270, 27, 0xbc, "mm/s",
			(40, 40, 2), 30, (21, 22, 23)),
	):
		for i, label in enumerate("XYZ"):
			yield Field(name.format(label), literal+stride*i, ui+4*i, cell+4*i, "f", unit,
				default[i], profile, sample[i], MOTION+dest+4*i, cell+4*i)


def travel():
	for i, label in enumerate("XYZ"):
		yield Field(label+"_MAX_LENGTH", 0x6da54+16*i, 0x29c+4*i, 145+4*i, "f", "mm",
			230, (105, 105, 210)[i], 211+i, MOTION+0x194+8*i, 145+4*i)
		# Origins use high versioned cells and a distinct EPR copy.
		yield Field(label+"_MIN_POS", 0x6da84+12*i, 0x2a8+4*i, 0x6d8+4*i, "f", "mm",
			0, (-105, -105, 0)[i], -7-i, MOTION+0x198+8*i, 133+4*i)


def tools():
	for i in range(2):
		base = TOOLS+0x9c*i
		nv = 200+100*i
		yield Field(f"EXT{i}_STEPS_PER_MM", 0x6d72c+20*i, 0x234+4*i, nv, "f", "steps/mm",
			90, 367, 311+i, base+0x10, nv)
		yield Field(f"MAX_FEEDRATE_EXT{i}", 0x6d784+20*i, 0x248+4*i, nv+4, "f", "mm/s",
			50, 200, 171+i, base+0x18, nv+4)
		yield Field(f"MAX_ACCELERATION_EXT{i}", 0x6d824+24*i, 0x25c+4*i, nv+12, "f", "mm/s^2",
			1000, 1000, 921+i, base+0x1c, nv+12)


AXES = tuple(axes())
TRAVEL = tuple(travel())
EXTRUDERS = tuple(tools())
FIELDS = (GEOMETRY, *AXES, *TRAVEL, *EXTRUDERS)


def check_profile(directory):
	check_values(directory, FIELDS)


def checksum(image):
	data = bytearray(image)
	data[104] = (sum(data[:1100])-data[104]) & 255
	return bytes(data)


def normalized(values):
	out = dict(values)
	if out["DRIVE_SYSTEM"] == 3:
		for i in range(0, len(AXES), 3):
			x, y, z = AXES[i:i+3]
			out[x.key] = out[y.key] = out[z.key]
	return out


def inspect_motion(t, config, active, initial=False):
	m = t.m
	delta = config["DRIVE_SYSTEM"] == 3
	for f in FIELDS:
		expected = f.packed(config[f.key])
		require(m.cpu.mem_read(UI+f.ui, len(expected)) == expected, f.key)
		if f.live is None:
			continue
		if initial:
			match(t.unit.before_load, f.live, expected, f.key, RAM)
		require(m.cpu.mem_read(f.live, 4) == f.packed(active[f.key]), f.key)
	# The active E fields are initialized independently of the axes.
	for at, key in ((0x38, "EXT0_STEPS_PER_MM"), (0xb8, "MAX_FEEDRATE_EXT0"),
			(0x58, "MAX_ACCELERATION_EXT0"), (0x68, "MAX_ACCELERATION_EXT0")):
		require(m.read(MOTION+at) == bits(active[key]), key)
	for i, axis in enumerate("XYZ"):
		start = active[axis+"_MIN_POS"]
		length = active[axis+"_MAX_LENGTH"]
		scale = active[axis+"AXIS_STEPS_PER_MM"]
		low = 0 if delta else int(start*scale)
		high = int((active["Z_MAX_LENGTH"] if delta else start+length)*scale)
		require(m.read(MOTION+0x188+4*i) == low & 0xffffffff, axis, low)
		require(m.read(MOTION+0x17c+4*i) == high & 0xffffffff, axis, high)
		for at, prefix in ((0x6c, "MAX_"), (0x7c, "MAX_TRAVEL_")):
			rate = active[prefix+"ACCELERATION_UNITS_PER_SQ_SECOND_"+axis]
			require(m.read(MOTION+at+4*i) == int(rate*scale))


def report_config(t, active):
	lines = t.send("M360").decode().splitlines()
	for label in "XYZ":
		origin = active[label+"_MIN_POS"]
		size = active[label+"_MAX_LENGTH"]
		for suffix, value in (("Min", origin), ("Max", origin+size), ("Size", size),
				("PrintAccel", active["MAX_ACCELERATION_UNITS_PER_SQ_SECOND_"+label]),
				("TravelAccel", active["MAX_TRAVEL_ACCELERATION_UNITS_PER_SQ_SECOND_"+label])):
			require(f"Config:{label}{suffix}:{value:.2f}" in lines)
	for i in range(2):
		for suffix, prefix in (("MaxSpeed", "MAX_FEEDRATE_EXT"), ("Acceleration", "MAX_ACCELERATION_EXT")):
			value = active[prefix+str(i)]
			require(f"Config:Extr.{i+1}:{suffix}:{value:.2f}" in lines)
	geometry = "Delta" if active["DRIVE_SYSTEM"] == 3 else "Cartesian"
	require("Config:PrinterType:"+geometry in lines)


def report_epr(t, expected):
	report = t.send("M205").decode().splitlines()
	readings = {int(row.split()[1]): row.split()[2] for row in report if row.startswith("EPR:3 ")}
	delta = expected["DRIVE_SYSTEM"] == 3
	for f in FIELDS[1:]:
		value = expected[f.key]
		match(t.unit.eeprom, f.epr, f.packed(value), f.key)
		if delta and f in AXES and AXES.index(f)%3 != 2:
			require(f.epr not in readings)
			continue
		digits = 4 if f.epr <= 11 else 3
		require(readings[f.epr] == f"{value:.{digits}f}", f.key, readings[f.epr])


def exercise(record, delta):
	geometry = "delta" if delta else "cartesian"
	values = {f.key: f.sample for f in FIELDS}
	values["DRIVE_SYSTEM"] = 3 if delta else 0
	changes = [(f.ui, f.packed(values[f.key])) for f in FIELDS]
	changes.append((0x290, b"\x02"))
	t = record.boot(geometry+" input", updates=changes, delta=delta)
	before_reader(t, FIELDS, {f.key: f.default for f in FIELDS}, False)
	active = normalized(values)
	inspect_motion(t, values, active, True)
	report_config(t, active)
	# On a blank device the first save precedes the Z override.
	report_epr(t, values)
	t.send("M500")
	report_epr(t, active)
	inspect_motion(t, values, active)

	# Give each low EPR origin a different value from the versioned
	# origin. Restore all axes with distinct values, even in delta mode.
	image = bytearray(stored(t.unit.eeprom, FIELDS, values))
	image[0x698] = 2
	retained = dict(values)
	for i, axis in enumerate("XYZ"):
		retained[axis+"_MIN_POS"] = -2-i
		image[133+4*i:137+4*i] = pack("<f", -2-i)
	t = record.boot(geometry+" stored", checksum(image), fill=0xff, delta=delta)
	require(not t.unit.calls["nv_write"])
	before_reader(t, FIELDS, values, True)
	inspect_motion(t, values, normalized(retained), True)
	report_config(t, normalized(retained))
	report_epr(t, retained)
	t.send("M502")
	inspect_motion(t, values, active)
	report_config(t, active)
	report_epr(t, retained)
	t.send("M501")
	inspect_motion(t, values, normalized(retained))
	report_epr(t, retained)


def verify(sections, entries, raw=None, offsets=None, update=False):
	check_names(raw, FIELDS)
	record = SettingsRecord(sections, entries, raw, offsets)
	for delta in (False, True):
		exercise(record, delta)
	return record.finish(REFERENCE, update)


def self_test(sections, entries):
	return verify(sections, entries)
