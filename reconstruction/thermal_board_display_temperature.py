"""Check the live temperature used for G1 after the home page is redrawn."""
from pathlib import Path
from struct import unpack

from machine import require
from thermal_board_eeprom import DeviceRecord, ROOM, TIM4, h, periodic, pwm
from thermal_board_test import bits, link

REFERENCE = Path(__file__).with_name("thermal_board_display_temperature.tsv")

# Filter output, normal temperature in hundredths, and whether the home
# label adds one to the stored temperature. Check each transition with
# the closest available count on either side.
READINGS = (
	(1064, 15017, False),
	(1067, 15000, False),
	(1068, 14995, True),
	(1072, 14976, True),
	(1077, 14951, True),
	(1078, 14946, False),
	(1087, 14902, False),
	(1088, 14898, True),
	(1097, 14854, True),
	(1098, 14849, False),
)


def supply(unit, counts):
	# A constant ADC input gives a multiple of four. Interleave adjacent
	# inputs for the intermediate counts. All 64 samples pass through the
	# original filter, including those taken while the extruder runs.
	if counts % 4:
		def sample(u, pc, size, data):
			m = unit.m
			high = m.read(pwm.COUNT) % 4 < counts % 4
			m.write(pwm.SAMPLES, (counts & ~3)+4*high, 2)

		unit.at(unit.entries["q5_tim4_irq"], sample)
		unit.u.ctl_flush_tb()


def moves(trial, allow):
	m = trial.m
	expected = (0, 0, 0, 9 if allow else 0)
	require(not trial.send("G92 E0"))
	require(not trial.send("M82"))
	require(not trial.send("G1 E0.1 F600"))
	require(trial.pulses() == expected and m.read(link.line.PLANNED+12) == 9)
	require(not trial.send("M83"))
	require(not trial.send("G1 E0.1 F600"))
	require(trial.pulses() == expected and m.read(link.line.PLANNED+12) == (18 if allow else 9))
	require(not m.read(periodic.DUE, 1))


def exercise(trial, counts, normal, increment):
	m = trial.m
	require(m.read(h.CONFIG+0x60) == bits(150))
	for unit in trial.boards:
		supply(unit, counts)
	for interval in range(1, 17):
		require(not trial.control(counts, ROOM))
		require(trial.unit.clock.count[TIM4] == 390*interval)
		require(m.read(pwm.FILTERED, 2) == counts and m.read(h.FIRST+4, 2) == 4092-counts)
		require(m.read(h.BED+8) == bits(25) and not m.read(h.DUTY, 2))
		require(not m.read(h.FIRST+12) and not m.read(h.BED+12))
		if interval == 1:
			reading = unpack("<f", m.cpu.mem_read(h.FIRST+8, 4))[0]
		added = {5: 2, 15: 1}.get(interval, 0) if increment else 0
		require(m.read(h.FIRST+8) == bits(reading+added), counts, interval)
		if interval in (4, 5, 6, 10, 15, 16):
			value = normal+100*added
			report = f"T:{value//100}.{value%100:02d} /0 B:25.00 /0 B@:0 @:0\r\n"
			require(trial.send("M105") == report.encode(), counts, interval)
			moves(trial, value >= 15000)
			require(m.read(h.FIRST+8) == bits(reading+added))
	require(trial.unit.visits["q5_refresh_screen"] == 3)
	require(trial.unit.visits["q5_home_tool_labels"] == 3 and not trial.unit.writes)


def verify(sections, entries, raw=None, offsets=None, update=False):
	record = DeviceRecord(sections, entries, raw, offsets)
	for counts, normal, increment in READINGS:
		with record.connected(0, f"ADC {counts}") as trial:
			exercise(trial, counts, normal, increment)
	return record.finish(REFERENCE, update)


def self_test(sections, entries):
	return verify(sections, entries)
