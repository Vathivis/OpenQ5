"""Check volatile, persisted and rejected PID records in the linked application."""
from pathlib import Path
from struct import pack

from machine import require
import thermal_control_test as h
from thermal_board_pid import Record, coefficients
from thermal_pid_restart_test import HEATERS, READINGS

REFERENCE = Path(__file__).with_name("thermal_board_gains.tsv")
MODES = (216, 106)
FACTORY = (pack("<3f", 24, 0.88, 80), pack("<3f", 196, 33.02, 290))
UPDATED = pack("<3f", 10.125, 2.5, 24.75)
FINAL = pack("<3f", 10.125, 1.25, 24.75)


def limits(trial, channel, gain):
	high, low = (255, 80) if channel else (230, 40)
	data = trial.m.cpu.mem_read(HEATERS[channel]+0x2c, 8)
	require(data == pack("<2f", high*10/gain, low*10/gain))


def saved(trial, channel, expected):
	nv = trial.unit.eeprom
	at = MODES[channel]
	require(nv[at] == 1 and nv[at+2:at+14] == expected)
	require(nv[104] == (sum(nv[:1100])-nv[104]) & 255)


def edit(trial, channel):
	heater, offset = HEATERS[channel], MODES[channel]
	m = trial.m
	count = trial.unit.calls["nv_write"]
	require(coefficients(trial, channel) == FACTORY[channel])
	require(b"SelectExtruder:0" in trial.send(f"M206 T0 P{offset} S1"))
	require(m.read(heater+3, 1) == 1 and trial.unit.calls["nv_write"] == count+2)
	saved(trial, channel, FACTORY[channel])
	report = trial.send("M205")

	require(not trial.send(f"M204 S{channel} X10.125 Y2.5 Z24.75"))
	require(coefficients(trial, channel) == UPDATED)
	limits(trial, channel, 2.5)
	require(trial.send("M205") == report)
	saved(trial, channel, FACTORY[channel])
	require(trial.send("M500") == b"Info:Configuration stored to EEPROM.\r\n")
	saved(trial, channel, UPDATED)
	require(trial.unit.calls["nv_write"] == count+70)
	require(trial.send("M205") != report)

	# With zero Ki the stock limit helper leaves both previous bounds.
	require(not trial.send(f"M204 S{channel} Y0"))
	require(coefficients(trial, channel) == pack("<3f", 10.125, 0, 24.75))
	limits(trial, channel, 2.5)
	saved(trial, channel, UPDATED)
	require(b"Configuration loaded from EEPROM" in trial.send("M501"))
	require(coefficients(trial, channel) == UPDATED)
	require(b"SelectExtruder:0" in trial.send(f"M206 T3 P{offset+6} X1.25"))
	require(trial.unit.calls["nv_write"] == count+72)
	require(coefficients(trial, channel) == FINAL)
	limits(trial, channel, 1.25)
	saved(trial, channel, FINAL)
	return bytes(trial.unit.eeprom)


def exercise(trial, channel, valid):
	heater = HEATERS[channel]
	expected = 1 if valid else (0 if channel else 3)
	require(trial.m.read(heater+3, 1) == expected)
	require(coefficients(trial, channel) == (FINAL if valid else FACTORY[channel]))
	if valid:
		limits(trial, channel, 1.25)
		saved(trial, channel, FINAL)
	require(trial.send("M104 S200") == b"TargetExtr0:200\r\n")
	require(trial.send("M140 S60") == b"TargetBed:60\r\n")
	duties = []
	for hot, bed in [READINGS[1], (436, 3428), READINGS[0], READINGS[1], READINGS[1]]:
		require(not trial.control(hot, bed))
		duties.append(trial.m.read(h.DUTY, 2))
	if not valid:
		require(duties == [0xff00, 0, 0, 0xff00, 0xff00])
	elif channel:
		require(duties == [0, 0, 0, 0x7b00, 0xff00])
	else:
		require(duties == [0xff00, 0, 0, 0xff5f, 0xffff])


def verify(sections, entries, raw=None, offsets=None, update=False):
	record = Record(sections, entries, raw, offsets)
	for channel in (0, 1):
		image = edit(record.start(channel, "edit"), channel)
		# A valid checksum can itself be zero on the bed profile.
		require(image[104] == (0 if channel else 181))
		good = record.start(channel, "saved", image, 0xff)
		require(not good.unit.calls["nv_write"] and good.unit.eeprom == image)
		exercise(good, channel, True)

		# One simulated EEPROM bit changes in Ki, without a new checksum.
		damaged = bytearray(image)
		damaged[MODES[channel]+7] ^= 1
		bad = record.start(channel, "corrupt", bytes(damaged), 0x23)
		require(bad.unit.calls["nv_write"] == 169)
		repaired = bytes(bad.unit.eeprom)
		require(repaired[104] == (sum(repaired[:1100])-repaired[104]) & 255)
		exercise(bad, channel, False)
		again = record.start(channel, "repaired", repaired, 0xff)
		require(not again.unit.calls["nv_write"] and again.unit.eeprom == repaired)
		exercise(again, channel, False)
	return record.finish(REFERENCE, update)


def self_test(sections, entries):
	return verify(sections, entries)
