"""Check startup with each distinct EEPROM state from a PID save."""
from collections import Counter
import gc
from pathlib import Path
from struct import pack

from machine import require
from thermal_board_eeprom import DeviceRecord, calibrate, pid, h

REFERENCE = Path(__file__).with_name("thermal_board_interrupted.tsv")


def snapshots(before, saved, writes):
	# A power loss is modeled only between completed byte writes.
	# Two cuts that leave identical bytes give the same input after reset.
	yield 0, before
	memory = bytearray(before)
	for count, (pos, old, new) in enumerate(writes, 1):
		require(memory[pos] == old)
		memory[pos] = new
		if old != new:
			yield count, bytes(memory)
	require(memory == saved)


def repaired(image, factory):
	# The delta startup profile keeps the bytes in the motion section
	# even when only part of a float was updated. It replaces the PID
	# records with the factory values before writing a new checksum.
	expected = bytearray(factory)
	expected[3:73] = image[3:73]
	expected[104] = (sum(expected[:1100])-expected[104]) & 255
	return bytes(expected)


def check_reset(trial, previous, expected, invalid, tuned):
	unit, m = trial.unit, trial.m
	require(unit.calls["nv_write"] == (169 if invalid else 0))
	require(unit.eeprom == expected, trial.label, "unexpected repair")
	require(expected[104] == (sum(expected[:1100])-expected[104]) & 255)
	require(m.cpu.mem_read(0x20001f44, 12) == pack("<3f", 400, 400, 400))
	for channel, offset in enumerate((216, 106)):
		require(m.read(pid.HEATERS[channel]+3, 1) == expected[offset])
		require(pid.coefficients(trial, channel) == expected[offset+2:offset+14])
		require((expected[offset] == 1) == (channel == tuned))
	require((previous == expected) == (not invalid))
	require(trial.send("M104 S200") == b"TargetExtr0:200\r\n")
	require(trial.send("M140 S60") == b"TargetBed:60\r\n")
	require(not trial.control(*pid.READINGS[1]))
	duty = 0 if tuned == 1 else 255
	require(m.read(h.DUTY, 2) == duty << 8)
	require(trial.send("M105") == f"T:194.59 /200 B:55.71 /60 B@:{duty} @:0\r\n".encode())
	require(unit.eeprom == expected)


def verify(sections, entries, raw=None, offsets=None, update=False):
	record = DeviceRecord(sections, entries, raw, offsets)
	tests, repairs = {}, {}
	for channel in (0, 1):
		with record.connected(channel, "write") as trial:
			factory, saved, _, writes = calibrate(trial, channel)
		if channel == 0:
			initial = factory
		require(factory == initial)
		cuts = list(snapshots(factory, saved, writes))
		require(len(cuts) == 38+channel and cuts[-1] == (230, saved))
		for count, image in cuts:
			invalid = 0 < count < 230
			require((image[104] != (sum(image[:1100])-image[104]) & 255) == invalid)
			expected = repaired(image, factory) if invalid else image
			if invalid:
				repairs.setdefault(expected, (channel, count))
			tests.setdefault(image, (channel, count, invalid, expected))

	require(len(tests) == 52 and len(repairs) == 24)
	interrupts, visits = Counter(), Counter()
	commands = starts = 0

	def reset(channel, label, image, expected, invalid=False, tuned=None):
		# Use the common board's byte-array EEPROM for the reset matrix.
		# Only the two source traces require the full peripheral devices.
		nonlocal commands, starts
		trial = record.start(channel, label, image, 0x23 if invalid else 0xff)
		check_reset(trial, image, expected, invalid, tuned)
		commands += trial.commands
		starts += 1
		interrupts.update(trial.unit.interrupts)
		visits.update(trial.unit.visits)
		record.trials.pop()
		if starts % 8 == 0:
			gc.collect()

	for image, (channel, count, invalid, expected) in tests.items():
		reset(channel, f"cut {count}", image, expected, invalid, channel if count == 230 else None)
	for image, (channel, count) in repairs.items():
		reset(channel, f"repaired {count}", image, image)
	result = record.finish(REFERENCE, update)
	interrupts.update(result["interrupts"])
	visits.update(result["visits"])
	result.update(starts=starts+result["starts"], commands=commands+result["commands"],
		interrupts=interrupts, visits=visits, distinct_images=len(tests), repaired_images=len(repairs))
	return result


def self_test(sections, entries):
	return verify(sections, entries)
