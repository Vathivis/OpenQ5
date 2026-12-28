"""Cross-check delta calibration, probe settings and the two radius records."""
from pathlib import Path
from struct import pack

from machine import require
from thermal_board_axes import MOTION, checksum
from thermal_board_config import (
	Field, SettingsRecord, RAM, UI, before_reader, check_names, check_values, match, stored,
)
from thermal_board_test import bits, h

REFERENCE = Path(__file__).with_name("thermal_board_geometry.tsv")
D = h.DERIVED
ROD_SQUARED = 0x20002050
RADIUS = 0x20002060
MIN_TOWER = 0x20002064
SCALE = 80
POINTS = (-80, -48, 80, -48, 0, 85)
# The separate UI endstop calibration has a different last Y value.
ENDSTOP = (-80, -48, 80, -48, 0, 90)


def points():
	for i in range(6):
		key = f"Z_PROBE_{'XY'[i%2]}{1+i//2}"
		yield Field(key, 0x6dd04+12*i, 0x2e0+4*i, 0x330+4*i, "f", "mm",
			0, POINTS[i], (-81, -49, 82, -50, 1, 84)[i], None, 0x330+4*i)


FIELDS = (
	Field("DELTA_MAX_RADIUS", 0x6dc70, 0x2c8, 0x39d, "f", "mm", 115, 105, 104, D+0x60, 0x39d),
	Field("PRINTER_RADIUS", 0x6dc84, 0x2cc, 0x67c, "f", "mm", 180, 180.8, 181.25, D+0x70),
	Field("DELTA_DIAGONAL_ROD", 0x6dc94, 0x2d0, 0x371, "f", "mm", 300, 215, 216, D+0x38, 0x371),
	Field("DELTA_FLOOR_SAFETY_MARGIN_MM", 0x6dca8, 0x2d4, 0x680, "f", "mm", 0, 15, 16, D+0x64),
	Field("FEATURE_Z_PROBE", 0x6dcc8, 0x2d8, 0x684, "B", "flag", 0, 1, 1),
	Field("BED_LEVELING_METHOD", 0x6dcdc, 0x2d9, 0x688, "B", "mode", 0, 0, 1),
	Field("Z_PROBE_HEIGHT", 0x6dcf4, 0x2dc, 0x328, "f", "mm", 39.91, 18, 19.25, None, 0x328),
	*points(),
	Field("END_EFFECTOR_HORIZONTAL_OFFSET", 0x6dd4c, 0x2f8, 0x72c, "f", "mm", 28.5, 40, 41, D+0x68),
	Field("CARRIAGE_HORIZONTAL_OFFSET", 0x6dd6c, 0x2fc, 0x730, "f", "mm", 25.5, 14.5, 13, D+0x6c),
	Field("ROD_RADIUS", 0x6dd88, 0x300, 0x734, "f", "mm", 157.6, 106.7, 107.5, RADIUS, 0x375),
	Field("BED_LEVELING_GRID_SIZE", 0x6dd94, 0x304, 0x738, "f", "count", 5, 5, 4),
	Field("Z_PROBE_SPEED", 0x6ddac, 0x308, 0x32c, "f", "mm/s", 80, 2, 3.25, None, 0x32c),
	Field("Z_PROBE_XY_SPEED", 0x6ddbc, 0x30c, 0x348, "f", "mm/s", 200, 30, 31.5, None, 0x348),
	Field("Z_PROBE_ON_HIGH", 0x6e2d0, 0x340, 0x7a8, "B", "flag", 1, 0, 0),
	Field("cfg_G33_delta_radius", 0x6e3c4, 0x374, 0x7e1, "i", "mm", 80, 86, 87),
)


def check_profile(directory):
	from sd_profile import read_config

	check_values(directory, FIELDS)
	for i in range(3):
		key = f">cfg_endstop_high_diff{i+1}:".encode()
		line, = (line for line in read_config(directory).splitlines() if line.startswith(key))
		data = line[len(key):].partition(b"#")[0].strip()
		require(tuple(map(int, data.split(b","))) == ENDSTOP[2*i:2*i+2])


def configure(values):
	updates = [(f.ui, f.packed(values[f.key])) for f in FIELDS]
	updates.extend(((0x220, b"\x03"), (0x228, pack("<3f", SCALE, SCALE, SCALE)),
		(0x1f4, pack("<6i", *ENDSTOP))))
	return updates


def rod_cache(t, length, adjustments=(0, 0, 0)):
	for i, change in enumerate(adjustments):
		ticks = int((length+change)*SCALE)
		require(t.m.read(ROD_SQUARED+4*i) == ticks*ticks, i, length, change)


def inspect(t, values, active_radius, corrections=(0, 0, 0)):
	m = t.m
	for f in FIELDS:
		expected = f.packed(values[f.key])
		require(m.cpu.mem_read(UI+f.ui, len(expected)) == expected, f.key)
		if f.live is not None:
			match(t.unit.before_load, f.live, expected, f.key, RAM)
			copy = active_radius if f.live == RADIUS else values[f.key]
			require(m.read(f.live) == bits(copy), f.key)
	require(m.cpu.mem_read(UI+0x1f4, 24) == pack("<6i", *ENDSTOP))
	require(m.read(MIN_TOWER) == SCALE*values["DELTA_FLOOR_SAFETY_MARGIN_MM"])
	require(m.read(MOTION+0x144) == bits(values["DELTA_MAX_RADIUS"]**2))
	correction = values["cfg_G33_delta_radius"]*SCALE
	require(m.read(MOTION+8) == correction//2 and m.read(MOTION+12) == correction)
	match(t.unit.eeprom, 0x3a5, pack("<3f", *corrections), "individual rod corrections")
	rod_cache(t, values["DELTA_DIAGONAL_ROD"], corrections)
	rows = t.send("M205").decode().splitlines()
	for f in FIELDS:
		if f.epr is None:
			continue
		value = active_radius if f.live == RADIUS else values[f.key]
		match(t.unit.eeprom, f.epr, f.packed(value), f.key)
		require(any(row.startswith(f"EPR:3 {f.epr} {value:.3f} ") for row in rows), f.key)
	require(b"Config:ZProbe:1\r\n" in t.send("M360"))


def calibrate(t):
	m = t.m
	def cell(at, value):
		match(t.unit.eeprom, at, pack("<f", value), "calibration")

	# The original prefers I over D over R. The per-tower corrections
	# below use X and Y in addition to the selected main adjustment.
	require(not t.send("M665 I0.5 D3 R1"))
	cell(0x7c5, 0.5)
	cell(0x371, 216)
	cell(0x375, 107.5)
	require(m.read(0x20001cd4) == bits(0.5))
	require(not t.send("M665 D1 R-1 X0.25 Y-0.5"))
	cell(0x371, 217)
	cell(0x375, 107.5)
	cell(0x3a5, 0.25)
	cell(0x3a9, -0.5)
	require(m.read(UI+0x2d0) == bits(217) and m.read(D+0x38) == bits(216))
	rod_cache(t, 216)
	# R changes both copies. Only this branch immediately recalculates
	# the three squared rod lengths from the new EEPROM values.
	require(not t.send("M665 R0.5"))
	for at in (0x734, 0x375):
		cell(at, 108)
	require(m.read(UI+0x300) == m.read(RADIUS) == bits(108))
	rod_cache(t, 217, (0.25, -0.5, 0))
	require(not t.send("M665 D1"))
	cell(0x371, 218)
	rod_cache(t, 217, (0.25, -0.5, 0))
	t.send("M501")
	rod_cache(t, 218, (0.25, -0.5, 0))
	# M502 uses the derived value from startup. The UI copy remains
	# changed and is the base of the next relative D command.
	t.send("M502")
	cell(0x371, 216)
	require(m.read(UI+0x2d0) == bits(218))
	rod_cache(t, 216, (0.25, -0.5, 0))
	require(not t.send("M665 D1"))
	cell(0x371, 219)
	rod_cache(t, 216, (0.25, -0.5, 0))
	return bytes(t.unit.eeprom)


def verify(sections, entries, raw=None, offsets=None, update=False):
	check_names(raw, FIELDS)
	if raw is not None:
		for i in range(3):
			key = f">cfg_endstop_high_diff{i+1}:\0".encode()
			match(raw, 0x6e370+28*i, key, key)
	record = SettingsRecord(sections, entries, raw, offsets)
	values = {f.key: f.sample for f in FIELDS}
	t = record.boot("input", updates=configure(values), delta=True)
	before_reader(t, FIELDS, {f.key: f.default for f in FIELDS}, False)
	require(t.unit.pre_reader[0x1f4:0x20c] == pack("<6i", -100, -60, 100, -60, 0, 100))
	inspect(t, values, 107.5)
	match(t.unit.eeprom, 0x734, pack("<f", 157.6), "startup radius")
	image = bytearray(calibrate(t))

	# Keep the measured 108-mm EPR radius while loading the archived
	# 106.7-mm profile radius. Supply each group of points separately.
	values = {f.key: f.profile for f in FIELDS}
	image[0x66c] = 3
	image[0x7c9:0x7e1] = pack("<6i", *ENDSTOP)
	retained = checksum(stored(image, FIELDS, values))
	t = record.boot("stored", retained, fill=0xff, delta=True)
	before_reader(t, FIELDS, values, True)
	require(t.unit.eeprom == retained and not t.unit.calls["nv_write"])
	inspect(t, values, 108, (0.25, -0.5, 0))
	require(not t.send("M665 R0.5"))
	require(t.m.read(UI+0x300) == t.m.read(RADIUS) == bits(107.2))
	for at in (0x734, 0x375):
		match(t.unit.eeprom, at, pack("<f", 107.2), "radius after R")
	image = bytes(t.unit.eeprom)
	values["ROD_RADIUS"] = 107.2
	t = record.boot("after R", image, delta=True)
	require(t.unit.eeprom == image and not t.unit.calls["nv_write"])
	before_reader(t, FIELDS, values, True)
	inspect(t, values, 107.2, (0.25, -0.5, 0))
	return record.finish(REFERENCE, update)


def self_test(sections, entries):
	return verify(sections, entries)
