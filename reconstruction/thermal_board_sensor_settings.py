"""Trace the saved sensor selections to the next start of the controller."""
from pathlib import Path
from struct import pack

from machine import FLASH, require
from settings import MIRROR
from thermal_board_display_interrupt import FaultRecord
from thermal_board_profile import check_profile as check_q5, profile, settings
from thermal_board_test import h, pwm

REFERENCE = Path(__file__).with_name("thermal_board_sensor_settings.tsv")
# File key, offset in the mapped application and EEPROM cell.
SENSORS = (
	(b">EXT0_TEMPSENSOR_TYPE", 0x6d6a8, 0x670),
	(b">EXT1_TEMPSENSOR_TYPE", 0x6d6c0, 0x674),
	(b">HEATED_BED_SENSOR_TYPE", 0x6d6d8, 0x678),
)
DEFAULTS = (1, 1, 1)
EDITED = (2, 102, 8)


def check_profile(directory):
	from sd_profile import read_config

	check_q5(directory)
	lines = read_config(directory).splitlines()
	for index, (key, _, _) in enumerate(SENSORS):
		line, = (s for s in lines if s.startswith(key))
		field, note = line.split(b"#", 1)
		require(field.split() == [key, b"1"] and b"100k" in note)
		require((b"MAX31855" in note and b"102" in note) == (index < 2))


def labels(raw):
	for key, offset, _ in SENSORS:
		require(raw[offset:offset+len(key)+1] == key+b"\0")
		# This excludes literal absolute pointers only. It cannot rule
		# out calculated addresses or identify the absent parser.
		require(raw.find(pack("<I", FLASH+offset), 0x8000) == -1)


def channels(t, saved, live):
	m = t.m
	for i, (_, _, cell) in enumerate(SENSORS):
		require(t.unit.eeprom[cell] == m.read(MIRROR+cell, 1) == saved[i])
		require(m.read(h.CONFIG+5+i, 1) == live[i])
	require(m.read(h.FIRST+1, 1) == live[0] and m.read(h.BED+1, 1) == live[2])
	require(not m.read(h.FIRST+0x9c+1, 1))  # No second tool on the Q5 profile.
	require(m.read(h.DERIVED+0x14, 1) == 2 and not m.read(h.DUTY, 2))


def measure(t, restored):
	require(not t.control(1000, 2400))
	require(t.m.read(pwm.FILTERED, 4) == (1000 | 2400 << 16))
	require(not t.m.read(h.ERRORS, 1) and not t.m.read(h.DUTY, 2))
	hot, bed = ("175.23", "94.30") if restored else ("153.81", "98.53")
	line = f"T:{hot} /0 B:{bed} /0 RAW1:2400 B@:0 @:0 RAW0:1000\r\n"
	require(t.send("M105 X1") == line.encode())


def change(t, image):
	settings(t, image)
	channels(t, DEFAULTS, DEFAULTS)
	expected = bytearray(image)
	writes = []
	for i, (_, _, cell) in enumerate(SENSORS):
		# In-range byte writes to the emulated EEPROM only. These codes
		# all have conversion paths. Heater targets stay zero.
		out = t.send(f"M206 T0 P{cell} S{EDITED[i]}")
		require(out.startswith(b"Transformation matrix:"))
		expected[cell] = EDITED[i]
		writes.append((cell, 1, EDITED[i]))
		require(t.unit.writes == writes and t.unit.eeprom == expected)
		channels(t, EDITED[:i+1]+DEFAULTS[i+1:], DEFAULTS)
	require(t.send("M501").endswith(b"Info:Configuration loaded from EEPROM.\r\n"))
	channels(t, EDITED, DEFAULTS)
	require(t.unit.writes == writes)
	require(b"Info:Configuration reset to default" in t.send("M502"))
	require(len(t.unit.writes) == 363)
	channels(t, EDITED, DEFAULTS)
	require(t.send("M500") == b"Info:Configuration stored to EEPROM.\r\n")
	require(len(t.unit.writes) == 593)
	channels(t, EDITED, DEFAULTS)
	# The normal EPR report does not advertise any of the three cells.
	out = t.send("M205")
	rows = [line.split(maxsplit=3) for line in out.splitlines() if line.startswith(b"EPR:")]
	require(len(out) == 2697 and rows and b"sensor" not in out.lower())
	reported = {int(row[1]) for row in rows}
	require(not any(cell in reported for _, _, cell in SENSORS))
	measure(t, False)
	return bytes(t.unit.eeprom)


def verify(sections, entries, raw=None, offsets=None, update=False):
	if raw is not None:
		labels(raw)
	record = FaultRecord(sections, entries, raw, offsets)
	image = profile(record)
	with record.connected(0, "change", image) as t:
		saved = change(t, image)
	with record.connected(0, "reload", saved, 0xff) as t:
		require(t.unit.eeprom == saved and t.unit.chip.access.total() == 2048)
		channels(t, EDITED, EDITED)
		measure(t, True)
		require(not t.unit.writes)
	return record.finish(REFERENCE, update)


def self_test(sections, entries):
	return verify(sections, entries)
