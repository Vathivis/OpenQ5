"""Identify the six groups of endstop settings by switch reports and motor pulses."""
from pathlib import Path
from struct import pack

from machine import require
from thermal_board_axes import MOTION
from thermal_board_config import Field, SettingsRecord, RAM, UI, before_reader, check_names, check_values, match, stored
from thermal_board_test import h

REFERENCE = Path(__file__).with_name("thermal_board_endstops.tsv")
INPUTS = (0x4221013c, 0x42210130, 0x4221012c, 0x42220110)
# X and Y each have one physical switch input for both direction labels.
INPUT_FOR = (0, 1, 2, 0, 1, 3)
LIMITS = (3, 5, 7)
SCALE = 10


def endstops():
	for group, (name, literal, stride, default, profile, sample) in enumerate((
		("ENDSTOP_{}_MIN_INVERTING", 0x6daa8, 28, 1, 1, (1, 0, 1)),
		("ENDSTOP_{}_MAX_INVERTING", 0x6dafc, 28, 0, 0, (1, 0, 1)),
		("MIN_HARDWARE_ENDSTOP_{}", 0x6db50, 24, 1, 0, (1, 0, 1)),
		("MAX_HARDWARE_ENDSTOP_{}", 0x6db98, 24, 0, 1, (0, 1, 1)),
		("min_software_endstop_{}", 0x6dbe0, 24, 0, 0, (1, 0, 1)),
		("max_software_endstop_{}", 0x6dc28, 24, 1, 1, (0, 1, 1)),
	)):
		for i, axis in enumerate("xyz" if group >= 4 else "XYZ"):
			index = 3*group+i
			yield Field(name.format(axis), literal+stride*i, 0x2b4+index, 0x6e4+4*index,
				"B", "flag", default, profile, sample[i], h.DERIVED+index)


FIELDS = tuple(endstops())


def check_profile(directory):
	check_values(directory, FIELDS)


def pins(t, mask):
	for unit in t.boards:
		for i, alias in enumerate(INPUTS):
			unit.m.write(alias, (mask >> i) & 1)
		# The alternate probe path reads PA11 through the port register.
		unit.m.write(0x40010808, 0x14 | ((mask >> 2) & 1) << 11)


def switches(t, flags, probe_high):
	m = t.m
	latched = m.read(MOTION+0x1f0)
	for mask in (*range(16), 0):
		pins(t, mask)
		reply = "endstops hit: "
		state = 0
		for bit in range(6):
			axis = bit//2
			index = axis+3*(bit%2)
			if not flags[6+index]:
				continue
			pin = (mask >> INPUT_FOR[index]) & 1
			pressed = pin != flags[index]
			state |= pressed << bit
			name = "xyz"[axis]+("_max" if bit%2 else "_min")
			reply += name+(":H " if pressed else ":L ")
		probe = bool(state & 16) if flags[8] else ((mask >> 2) & 1) == probe_high
		reply += "Z-probe state:"+("H " if probe else "L ")+"\r\n"
		state |= probe << 7
		latched |= state
		calls = t.unit.visits["q5_sample_endstops"]
		answer = t.send("M119")
		require(answer == reply.encode(), mask, answer, reply)
		require(t.unit.visits["q5_sample_endstops"] == calls+2)
		require(m.read(MOTION+0x1e8) == state and m.read(MOTION+0x1ec) == state)
		require(m.read(MOTION+0x1f0) == latched)


def travel(t, flags):
	start = [0, 0, 0]
	for distance in (-2, 9):
		target = []
		for i in range(3):
			number = max(distance, 0) if flags[12+i] else distance
			if flags[15+i]:
				number = min(number, LIMITS[i])
			target.append(number*SCALE)
		require(not t.send(f"G1 X{distance} Y{distance} Z{distance} F600"))
		pulses = tuple(abs(b-a) for a, b in zip(start, target))+(0,)
		require(t.pulses() == pulses, t.pulses(), pulses)
		require(t.m.cpu.mem_read(MOTION+0x8c, 12) == pack("<3i", *target))
		# M114 prints the logical request before any resynchronization.
		logical = f"X:{distance}.00 Y:{distance}.00 Z:{distance}.000 E:0.0000\r\n"
		require(t.send("M114") == logical.encode())
		start = target
	require(not t.send("M401"))
	x, y, z = (n//SCALE for n in start)
	expected = f"X:{x}.00 Y:{y}.00 Z:{z}.000 E:0.0000\r\n"
	require(t.send("M114") == expected.encode())


def inspect(t, flags, probe_high):
	data = bytes(flags)
	require(t.m.cpu.mem_read(UI+0x2b4, 18) == data)
	match(t.unit.before_load, h.DERIVED, data, "derived switches", RAM)
	require(t.m.cpu.mem_read(h.DERIVED, 18) == data)
	require(t.m.read(UI+0x340, 1) == probe_high)
	image = bytes(t.unit.eeprom)
	switches(t, flags, probe_high)
	travel(t, flags)
	require(t.unit.eeprom == image)


def verify(sections, entries, raw=None, offsets=None, update=False):
	check_names(raw, FIELDS)
	record = SettingsRecord(sections, entries, raw, offsets)
	sample = [f.sample for f in FIELDS]
	# Short, unequal Cartesian travel makes each clamp visible. Only the
	# 18 flags and the probe polarity vary between the three inputs.
	updates = ((0x228, pack("<3f", SCALE, SCALE, SCALE)), (0x29c, pack("<3f", *LIMITS)),
		(0x2d8, b"\x01"), (0x340, b"\x01"), (0x2b4, bytes(sample)))
	t = record.boot("input", updates=updates)
	before_reader(t, FIELDS, {f.key: f.default for f in FIELDS}, False)
	inspect(t, sample, 1)
	for label, flags in (("saved", [f.profile for f in FIELDS]), ("opposite", [1-x for x in sample])):
		values = {f.key: x for f, x in zip(FIELDS, flags)}
		image = bytearray(stored(t.unit.eeprom, FIELDS, values))
		image[0x684] = 1
		image[0x7a8] = 0
		t = record.boot(label, bytes(image), fill=0xff)
		require(not t.unit.calls["nv_write"])
		before_reader(t, FIELDS, values, True)
		inspect(t, flags, 0)
	return record.finish(REFERENCE, update)


def self_test(sections, entries):
	return verify(sections, entries)
