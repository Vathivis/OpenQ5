"""Check the PID RAM copy, bus readback and subsequent reset on device faults."""
from pathlib import Path

from machine import require
from nv_bus import bits
from settings import MIRROR
from thermal_board_eeprom import DeviceRecord, pid
from thermal_board_gains import FACTORY, MODES, UPDATED, limits

REFERENCE = Path(__file__).with_name("thermal_board_eeprom_fault.tsv")


def disturb(unit, address, lost):
	# Acknowledge and decode every cycle in the normal chip model. In
	# one case the chip retains its old byte. In the other, a single bit
	# of the immediate readback is wrong and the stored byte is intact.
	chip = unit.chip
	decode = chip.command
	events = []

	def command(value):
		stage = chip.stage
		if stage == "data" and chip.address == address:
			previous = chip.image[address]
			decode(value)
			if lost:
				chip.image[address] = previous
			events.append(("write", previous, value, chip.image[address]))
		elif stage == "select" and chip.address == address:
			decode(value)
			if not lost:
				chip.incoming[3] ^= 1
			events.append(("read", list(chip.incoming)))
		else:
			decode(value)

	chip.command = command
	return events


def store(trial, channel, lost):
	at = MODES[channel]
	m = trial.m
	require(b"SelectExtruder:0" in trial.send(f"M206 T0 P{at} S1"))
	require(not trial.send(f"M204 S{channel} X10.125 Y2.5 Z24.75"))
	address = at+8
	old, new = FACTORY[channel][6], UPDATED[6]
	require(new == 0x20 and old != new)
	traces = [disturb(unit, address, lost) for unit in trial.boards]
	require(trial.send("M500") == b"Info:Configuration stored to EEPROM.\r\n")
	expected = [("write", old, new, old if lost else new), ("read", [0]+bits(old if lost else 0))]
	require(all(events == expected for events in traces))

	image = bytes(trial.unit.eeprom)
	copy = bytearray(image)
	copy[address] = new
	require(m.cpu.mem_read(MIRROR, 2048) == copy)
	require(copy[at+2:at+14] == UPDATED and copy[104] == (129 if channel else 54))
	require(copy[104] == (sum(copy[:1100])-copy[104]) & 255)
	require((image[104] != (sum(image[:1100])-image[104]) & 255) == lost)
	# Replace the active Ki, then ask for the saved settings again.
	# Observe whether either command reads the chip again.
	accesses = trial.unit.chip.access.total()
	require(not trial.send(f"M204 S{channel} Y8"))
	limits(trial, channel, 8)
	require(b"Configuration loaded from EEPROM" in trial.send("M501"))
	require(pid.coefficients(trial, channel) == UPDATED)
	limits(trial, channel, 2.5)
	line = b"EPR:3 112 2.500 Bed PID I-gain" if channel else b"EPR:3 222 2.5000 Extr.1 PID I-gain"
	require(line in trial.send("M205").splitlines())
	require(trial.unit.chip.access.total() == accesses and trial.unit.eeprom == image)
	return image


def restart(trial, channel, lost, image):
	unit = trial.unit
	writes = sum(count for (op, _), count in unit.chip.access.items() if op == "write")
	require(unit.chip.access.total() == (3203 if lost else 2048))
	require(writes == (599 if lost else 0))
	mode = (0 if channel else 3) if lost else 1
	require(trial.m.read(pid.HEATERS[channel]+3, 1) == mode)
	require(pid.coefficients(trial, channel) == (FACTORY[channel] if lost else UPDATED))
	require((unit.eeprom != image) == lost)
	require(unit.eeprom[104] == (sum(unit.eeprom[:1100])-unit.eeprom[104]) & 255)
	if lost:
		require(unit.eeprom[104] == 230)
	else:
		limits(trial, channel, 2.5)
	require(b"PID I-gain" in trial.send("M205"))
	require(not unit.writes)


def verify(sections, entries, raw=None, offsets=None, update=False):
	record = DeviceRecord(sections, entries, raw, offsets)
	for channel in (0, 1):
		for lost in (False, True):
			label = "lost write" if lost else "bad readback"
			with record.connected(channel, label) as trial:
				image = store(trial, channel, lost)
			with record.connected(channel, label+" restart", image, 0xff) as trial:
				restart(trial, channel, lost, image)
	return record.finish(REFERENCE, update)


def self_test(sections, entries):
	return verify(sections, entries)
