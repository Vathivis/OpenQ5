"""Check sensor numbers that return with unchanged, fixed or linear temperatures."""
from pathlib import Path
from struct import pack

from machine import require
from thermal_board_digital import retained
from thermal_board_display_interrupt import FaultRecord, run_timers
from thermal_board_profile import profile
from thermal_board_sensor_settings import check_profile
from thermal_board_test import ROOM, TIM4, bits, h, periodic, pwm
from thermal_missing_sensor_test import HEATERS

REFERENCE = Path(__file__).with_name("thermal_board_sensor_codes.tsv")

# Three live channels even when there are no ADC inputs. None of these
# synthetic profiles is the retained or supplied configuration of a Q5.
CASES = (
	((15, 49, 53), 3),
	((101, 255, 103), 0),
	((97, 98, 99), 3),
	((0, 62, 100), 3),
	((60, 61, 100), 3),
)


def conversion(code, adc):
	# Raw halfword, live float and displayed decimal string.
	if code == 0:
		return 25, 25, "25.00"
	if code == 60:
		return adc, adc*660/4096, {1000: "161.13", 744: "119.88"}[adc]
	if code == 61:
		return adc, adc*660/4096-250, "-248.07"
	if code == 62:
		return 4095, 4095*330/4096-50, "279.92"
	if code == 100:
		return adc, adc*330/4096, "315.18"
	if 97 <= code <= 99:
		return 4092-adc, 0, "0.00"
	return 4095, 0, "0.00"


def exercise(t, codes, inputs):
	m = t.m
	require(tuple(m.cpu.mem_read(h.CONFIG+5, 3)) == codes)
	require(m.read(h.DERIVED+0x14, 1) == inputs and m.read(h.DERIVED+0x34, 1) == 3)
	require(all(m.read(address+1, 1) == code for address, code in zip(HEATERS, codes, strict=True)))
	for k, tool in enumerate((1000, 744), 1):
		for b in t.boards:
			b.m.events.clear()
			run_timers(b, 390, (tool, ROOM))
			b.respond()
			b.run_to_poll(b.resume)
		require(not t.check(f"control {tool}"))
		require(t.unit.clock.count[TIM4] == 390*k)
		require(m.read(pwm.COUNT) == (390*k % 64 if inputs else 0))
		samples = (tool, 12, ROOM)
		require(m.cpu.mem_read(pwm.FILTERED, 6) == (pack("<3H", *samples) if inputs else bytes(6)))
		require(not m.read(periodic.DUE, 1) and not m.read(h.DUTY, 3) and not m.read(pwm.LATCH, 3))
		require(m.read(h.ERRORS, 1) == (2*k if codes[2] == 100 else 0))
		temps, counts = [], []
		for addr, code, adc in zip(HEATERS, codes, samples, strict=True):
			raw, value, text = conversion(code, adc)
			require(m.read(addr+4, 2) == raw and m.read(addr+8) == bits(value))
			require(not m.read(addr+12))
			temps.append(text)
			counts.append(4092-raw)
		line = f"T:{temps[0]} /0 B:{temps[2]} /0 RAW2:{counts[2]} B@:0 @:0"
		line += "".join(f" T{i}:{temps[i]} /0 @{i}:0 RAW{i}:{counts[i]}" for i in range(2))
		require(t.send("M105 X1") == line.encode()+b"\r\n")


def verify(sections, entries, raw=None, offsets=None, update=False):
	record = FaultRecord(sections, entries, raw, offsets)
	image = profile(record)
	for codes, inputs in CASES:
		saved = retained(image, codes[:2], codes[2])
		with record.connected(0, f"codes {codes}", saved) as t:
			exercise(t, codes, inputs)
			require(not t.unit.writes and t.unit.eeprom == saved)
	return record.finish(REFERENCE, update)


def self_test(sections, entries):
	return verify(sections, entries)
