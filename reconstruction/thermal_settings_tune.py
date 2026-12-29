"""Check the first M303 event with active sensor codes supplied by file."""
from machine import require
from thermal_settings_sensor_guard import ACTIVE, start
from thermal_tune_boundary import ABSENT, CASES, SCHEDULE, prepare, tune


def verify(sections, entries, directory=None):
	require(CASES == tuple((channel, tools) for channel, tools, bed in ACTIVE if bed))
	stops = pulses = interrupts = 0
	for code in ABSENT:
		for channel, tools in CASES:
			for count, inject in SCHEDULE:
				unit, active = start(sections, entries, channel, tools, 1, code)
				require(channel in active)
				before = (bytes(unit.eeprom), unit.calls["nv_write"], len(unit.disk.transfers))
				prepare(unit, count)
				# Unlike 109's retained one-tool state, the two-tool
				# file initializes both PWM limits before the first M303.
				_, on = tune(unit, channel, tools, code, count, inject, 255)
				require(before == (bytes(unit.eeprom), unit.calls["nv_write"], len(unit.disk.transfers)))
				stops += 1
				interrupts += inject
				pulses += on
	require((stops, pulses, interrupts) == (96, 18, 72))
	return dict(stops=stops, set_writes=pulses, injections=interrupts)
