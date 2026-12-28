"""Check the Q5 thermal settings and live extrusion threshold after reset."""
from pathlib import Path
import re
from struct import pack, pack_into, unpack

from machine import require
from thermal_board_display_interrupt import FaultRecord
from thermal_board_display_temperature import supply
from thermal_board_test import ROOM, TIM4, bits, h, link, periodic, pwm

REFERENCE = Path(__file__).with_name("thermal_board_profile.tsv")

# Numeric test inputs, EEPROM field format and cell(s). The stored user
# profile and live heater settings use separate copies of some fields.
FIELDS = (
	("DRIVE_SYSTEM", 3, "B", (0x66c,)),
	("EXT0_TEMPSENSOR_TYPE", 1, "B", (0x670,)),
	("EXT1_TEMPSENSOR_TYPE", 1, "B", (0x674,)),
	("HEATED_BED_SENSOR_TYPE", 1, "B", (0x678,)),
	("NUM_EXTRUDER", 1, "B", (0x698,)),
	("HAVE_HEATED_BED", 1, "B", (0x69c,)),
	("XAXIS_STEPS_PER_MM", 80, "f", (3,)),
	("YAXIS_STEPS_PER_MM", 80, "f", (7,)),
	("ZAXIS_STEPS_PER_MM", 80, "f", (11,)),
	("EXT0_STEPS_PER_MM", 367, "f", (200,)),
	("MAX_FEEDRATE_EXT0", 200, "f", (204,)),
	("MAX_ACCELERATION_EXT0", 1000, "f", (212,)),
	("MIN_EXTRUDER_TEMP", 175, "f", (0x68c,)),
	("MAX_EXTRUDER_TEMP", 275, "f", (0x690,)),
	("MAX_HEATED_BED_TEMP", 110, "f", (0x694,)),
	("cfg_ui_set_maxtemp", 260, "I", (0x60c,)),
	("cfg_ui_set_heated_bed_temp", 100, "I", (0x610,)),
	("EXT0_HEAT_MANAGER", 1, "B", (0x770, 216)),
	("EXT1_HEAT_MANAGER", 1, "B", (0x774,)),
	("EXT0_PID_INTEGRAL_DRIVE_MAX", 230, "B", (217,)),
	("EXT0_PID_INTEGRAL_DRIVE_MIN", 40, "B", (245,)),
	("EXT0_PID_P", 24, "f", (0x748, 218)),
	("EXT0_PID_I", 0.88, "f", (0x74c, 222)),
	("EXT0_PID_D", 80, "f", (0x750, 226)),
	("EXT1_PID_P", 24, "f", (0x760,)),
	("EXT1_PID_I", 0.88, "f", (0x764,)),
	("EXT1_PID_D", 80, "f", (0x768,)),
	("cfg_set_pla_nozzle_temp", 210, "I", (0x5b4,)),
	("cfg_set_pla_bed_temp", 50, "I", (0x5b8,)),
)


def check_profile(directory):
	# This is an independent check on the supplied test inputs. The
	# unmapped configuration-file reader is still a service boundary.
	from sd_profile import read_config

	values = {}
	for line in read_config(directory).splitlines():
		if line.startswith(b">"):
			key, value = re.split(rb"[:\s]+", line[1:].partition(b"#")[0].strip(), maxsplit=1)
			values[key.decode("ascii")] = value
	for key, expected, _, _ in FIELDS:
		require(float(values[key]) == expected, key, values[key])


def profile(record):
	# Get the base image from the running board. Apply only the specified
	# settings to a copy, then supply it as retained state on a new boot.
	with record.connected(0, "defaults") as trial:
		image = bytearray(trial.unit.eeprom)
		require(trial.m.read(h.CONFIG+0x60) == bits(150))
	for _, value, fmt, cells in FIELDS:
		for cell in cells:
			pack_into("<"+fmt, image, cell, value)
	image[104] = (sum(image[:1100])-image[104]) & 255
	require(image[104] == 86)
	return bytes(image)


def settings(trial, image):
	m = trial.m
	require(trial.unit.chip.access.total() == 2048 and trial.unit.eeprom == image)
	require(m.cpu.mem_read(h.CONFIG+4, 4) == bytes([3, 1, 1, 1]))
	require(m.cpu.mem_read(h.CONFIG+0x60, 20) == pack("<3f2I", 175, 275, 110, 260, 100))
	require(m.read(h.CONFIG+0x74, 2) == 0x101)
	require(m.cpu.mem_read(0x20001f44, 16) == pack("<4f", 80, 80, 80, 367))
	require(m.cpu.mem_read(h.FIRST, 4) == bytes([0, 1, 0, 1]))
	require(m.cpu.mem_read(h.BED, 4) == bytes([1, 1, 1, 0]))
	require(m.cpu.mem_read(h.FIRST+0x1c, 12) == pack("<3f", 24, 0.88, 80))
	require(m.cpu.mem_read(h.FIRST+0x18, 2) == bytes([230, 40]))
	require(m.read(h.DERIVED+0x14, 1) == 2 and m.read(0x2000cdcc, 2) == 1)
	require(m.cpu.mem_read(0x2000a22c+0x60, 8) == pack("<2f", 210, 50))


# Normal temperature in hundredths and the first and later display changes.
# At count 701 the reported 173.50 is slightly below 173.5 in RAM.
READINGS = (
	(682, 17504, False), (683, 17496, True), (684, 17488, True),
	(688, 17455, True), (689, 17447, False), (694, 17407, False),
	(695, 17398, True), (700, 17358, True), (701, 17350, False),
)


def exercise(trial, counts, normal, increment):
	m = trial.m
	for unit in trial.boards:
		supply(unit, counts)
	require(not trial.send("M83"))
	position = 0
	for interval in range(1, 17):
		require(not trial.control(counts, ROOM))
		require(trial.unit.clock.count[TIM4] == 390*interval)
		require(m.read(pwm.FILTERED, 2) == counts and m.read(pwm.FILTERED+2, 2) == ROOM)
		require(m.read(h.FIRST+4, 2) == 4092-counts and m.read(h.BED+4, 2) == 4092-ROOM)
		require(m.read(h.BED+8) == bits(25) and not m.read(h.DUTY, 2))
		if interval == 1:
			reading = unpack("<f", m.cpu.mem_read(h.FIRST+8, 4))[0]
			require((reading-int(reading) >= 0.5) == increment)
		added = {5: 2, 15: 1}.get(interval, 0) if increment else 0
		require(m.read(h.FIRST+8) == bits(reading+added))
		if interval in (4, 5, 6, 10, 15, 16):
			value = normal+100*added
			report = f"T:{value//100}.{value%100:02d} /0 B:25.00 /0 B@:0 @:0\r\n"
			require(trial.send("M105") == report.encode(), counts, interval)
			require(not trial.send("G1 E0.1 F600"))
			steps = 36 if value >= 17500 else 0
			position += steps
			require(trial.pulses() == (0, 0, 0, steps) and m.read(link.line.PLANNED+12) == position)
			require(not m.read(periodic.DUE, 1))
	require(not trial.unit.writes)


def verify(sections, entries, raw=None, offsets=None, update=False):
	record = FaultRecord(sections, entries, raw, offsets)
	image = profile(record)
	for counts, normal, increment in READINGS:
		with record.connected(0, f"Q5 {counts}", image, 0xff) as trial:
			settings(trial, image)
			exercise(trial, counts, normal, increment)
	return record.finish(REFERENCE, update)


def self_test(sections, entries):
	return verify(sections, entries)
