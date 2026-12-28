"""Follow tool offsets from versioned mm fields through the early step writes."""
from pathlib import Path
from struct import pack

from machine import require
from thermal_board_axes import MOTION, TOOLS, checksum
from thermal_board_config import Field, MIRROR, RAM, SettingsRecord, UI, before_reader, check_names, check_values

REFERENCE = Path(__file__).with_name("thermal_board_offsets.tsv")
SCALES = (81.25, 82.5, 83.75)
SOURCE = (1, 2, 3, 1.25, -1.125, 4)
CELLS = (231, 235, 290, 331, 335, 390)
FIELDS = tuple(Field(f"EXT{i//3}_{'XYZ'[i%3]}_OFFSET", 0x6e2e4+16*i, 0x344+4*i, 0x7ac+4*i,
	"f", "mm", 0, 0 if i in (3, 4) else None, SOURCE[i], TOOLS+0x9c*(i//3)+4+4*(i%3), CELLS[i])
	for i in range(6))


def check_profile(directory):
	# Only the second X and Y keys are active in the supplied profile.
	check_values(directory, FIELDS[3:5])


def inspect(t, source, scales, managers, repair=False):
	m = t.m
	positions = (0, 0, 0, source[3], source[4], 0)
	steps = [int(x*scales[i%3]) for i, x in enumerate(positions)]
	require(m.cpu.mem_read(UI+0x344, 24) == pack("<6f", *positions))
	require(m.cpu.mem_read(UI+0x35c, 24) == pack("<6i", *steps))
	at = MIRROR-RAM
	early = t.unit.before_load[at:at+2048]
	invalid = early != checksum(early)
	if early[0] == 1:
		require(invalid == repair)
		require(t.unit.visits["q5_settings_load"] == int(not repair))
		require(t.unit.visits["q5_settings_store"] == int(repair))
	require(t.unit.eeprom == checksum(t.unit.eeprom))
	for i, value in enumerate(managers):
		require(m.read(TOOLS+0x9c*i+0x33, 1) == t.unit.eeprom[216+100*i] == value)
	response = t.send("M205")
	for i, (f, value) in enumerate(zip(FIELDS, steps)):
		data = pack("<i", value)
		require(early[f.epr:f.epr+4] == t.unit.eeprom[f.epr:f.epr+4] == data, f.key)
		require(m.cpu.mem_read(f.live, 4) == data)
		row = f"EPR:2 {f.epr} {value} Extr.{1+i//3} {'XYZ'[i%3]}-offset [steps]\r\n"
		require(row.encode() in response, f.key)
	return steps


def select(t, expected):
	require(t.send("T1") == b"SelectExtruder:1\r\nFlowMultiply:100\r\n")
	require(t.pulses() == (0, 0, 0, 0))
	require(t.send("M114") == expected+b" Z:0.000 E:0.0000\r\n")
	require(t.send("T0") == b"SelectExtruder:0\r\nFlowMultiply:100\r\n")
	require(t.send("M114") == b"X:0.00 Y:0.00 Z:0.000 E:0.0000\r\n")


def boot(record, delta):
	updates = ((0x220, bytes([3*delta])), (0x290, b"\x02"), (0x228, pack("<3f", *SCALES)),
		(0x344, pack("<6f", *SOURCE)))
	name = "delta" if delta else "cartesian"
	t = record.boot(name+" input", updates=updates, delta=delta)
	before_reader(t, FIELDS, {f.key: f.default for f in FIELDS}, False)
	require(inspect(t, SOURCE, SCALES, (3, 3))[3:5] == [101, -92])
	image = bytearray(t.unit.eeprom)
	image[0x66c] = 3*delta
	image[0x698] = 2
	image[0x7ac:0x7c4] = pack("<6f", *SOURCE)
	image[216], image[316] = 1, 2
	image = checksum(image)
	t = record.boot(name+" retained", image, fill=0xff, delta=delta)
	before_reader(t, FIELDS, {f.key: f.sample for f in FIELDS}, True)
	require(t.unit.eeprom == image and not t.unit.calls["nv_write"])
	inspect(t, SOURCE, SCALES, (1, 2))
	select(t, b"X:1.21 Y:-1.10" if delta else b"X:1.24 Y:-1.12")
	return t


def cartesian(record):
	t = boot(record, False)
	image = bytearray(t.unit.eeprom)
	# Two distinct mm values truncate to the same X step. The settings
	# checksum covers only the low 1,100 bytes, not the mm representation.
	for x, changed in ((1.251, False), (1.5, True)):
		source = (*SOURCE[:3], x, *SOURCE[4:])
		image[0x7b8:0x7bc] = pack("<f", x)
		require(image == checksum(image))
		t = record.boot(f"X {x}", bytes(image))
		steps = inspect(t, source, SCALES, (3, 3) if changed else (1, 2), changed)
		require(steps[3] == (121 if changed else 101))
		require(t.unit.calls["nv_write"] == (156 if changed else 0))
		select(t, b"X:1.49 Y:-1.12" if changed else b"X:1.24 Y:-1.12")
	image = bytes(t.unit.eeprom)
	t = record.boot("after offset repair", image)
	inspect(t, source, SCALES, (3, 3))
	require(not t.unit.calls["nv_write"] and t.unit.eeprom == image)


def delta(record):
	t = boot(record, True)
	# M500 writes the three effective Z scales. The current offsets in
	# steps remain unchanged until the next reset.
	require(b"stored to EEPROM" in t.send("M500"))
	scales = (SCALES[2],)*3
	image = bytes(t.unit.eeprom)
	require(image[3:15] == pack("<3f", *scales))
	require(image[331:339] == pack("<2i", 101, -92))
	require(image == checksum(image))
	t = record.boot("delta reload after M500", image, delta=True)
	require(inspect(t, SOURCE, scales, (3, 3), True)[3:5] == [104, -94])
	require(t.unit.calls["nv_write"] == 191)
	select(t, b"X:1.24 Y:-1.12")
	image = bytes(t.unit.eeprom)
	t = record.boot("after delta repair", image, delta=True)
	inspect(t, SOURCE, scales, (3, 3))
	require(not t.unit.calls["nv_write"] and t.unit.eeprom == image)


def verify(sections, entries, raw=None, offsets=None, update=False):
	check_names(raw, FIELDS)
	record = SettingsRecord(sections, entries, raw, offsets)
	cartesian(record)
	delta(record)
	return record.finish(REFERENCE, update)


def self_test(sections, entries):
	return verify(sections, entries)
