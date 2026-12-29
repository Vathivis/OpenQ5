"""Check activation and repair of a retained selector on the guarded link."""
from machine import require
from settings import MIRROR
from thermal_early_sensor import CARDS, accepted, reject, save, settings, start, writes
from thermal_sensor_edit import ABSENT, CASES, SENSORS, drive


def verify(sections, entries, directory=None):
	count = 0
	for i, code in enumerate(ABSENT):
		fmt = CARDS[i % len(CARDS)]
		seed = start(sections, entries, fmt, bytes(2048), None)
		for channel, tools in CASES:
			case = (channel, tools, 1)
			cell = SENSORS[channel][2]
			chip = save(seed, case, 1)
			unit = start(sections, entries, fmt, chip, None)
			edited, _ = drive([unit], channel, tools, code)
			reject(sections, entries, fmt, edited, case, code, None)

			# A valid file field supplies a working RAM value. A second
			# M206 is needed to change the EEPROM for the next start.
			fixed = accepted(sections, entries, fmt, edited, case, 1, settings(case, 1))
			require(fixed.eeprom[cell] == code)
			fixed.send(f"M206 T0 P{cell} S1\n".encode())
			expected = bytearray(edited)
			expected[cell] = 1
			require(writes(fixed) == [("nv_write", cell, b"\1")])
			require(fixed.eeprom == expected == fixed.u.mem_read(MIRROR, 2048))
			accepted(sections, entries, fmt, bytes(fixed.eeprom), case, 1, None)
			count += 1
	require(count == 24)
	return dict(edited=count, blocked=count, file_corrections=count, saved_corrections=count)
