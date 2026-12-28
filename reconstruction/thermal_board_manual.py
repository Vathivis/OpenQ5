"""Follow the manual temperature limits from first boot through a real reload."""
from pathlib import Path
from struct import pack

import display_targets_board as d
from machine import require
from thermal_board_eeprom import ThermalDevices
from thermal_board_display_interrupt import FaultRecord
from thermal_board_preset import PanelTrial, panel
from thermal_board_profile import check_profile, profile
from thermal_board_test import bits, h

REFERENCE = Path(__file__).with_name("thermal_board_manual.tsv")
LIMITS = h.CONFIG+0x6c
TOOL, BED = d.UI+0x4c, d.UI+0x54


def screen(t, bed, value):
	require(d.caption(t.m, 0x2000c592) == f"25/{value}".encode())
	require(d.caption(t.m, 0x2000c594) == (b"Bed" if bed else b"T1"))
	require(t.m.read(d.UI+0x6e, 1) == int(bed))


def enter(t):
	require(not t.tap(110, 125, 31))
	t.report("0.00", "0.00", 0, 0, 0)
	require(not t.tap(30, 60, 9))
	t.report("25.00", "25.00", 0, 0, 0)
	require(t.m.read(TOOL) == bits(180) and t.m.read(BED) == bits(50))
	require(t.m.read(d.UI+0x6f, 1) == 1)
	screen(t, False, 180)


def first_and_second(record):
	image = bytes(2048)
	for restart in (0, 1):
		with d.interactive(*record.arguments, d.HEAT, d.FORMATS, 0xee, image=image) as boards:
			for unit in boards:
				ThermalDevices.watch(unit)
			t = PanelTrial(boards, record.rows, f"0\tdefaults {restart}")
			record.trials.append(t)
			t.commands = 1
			m = t.m
			t.report("0.00", "0.00", 0, 0, 0)
			if restart:
				require(t.unit.chip.access.total() == 2048 and t.unit.eeprom == image)
			else:
				image = bytes(t.unit.eeprom)
			# No edited image in this pair. Save uses float-to-integer
			# conversion, but restore puts those words in the float slots.
			require(image[0x60c:0x614] == pack("<2I", 260, 120))
			require(m.cpu.mem_read(LIMITS, 8) == pack("<2I" if restart else "<2f", 260, 120))
			enter(t)
			hot, bed = (0, 0) if restart else (181, 51)
			tool_word, bed_word = (260, 120) if restart else (bits(181), bits(51))
			require(t.tap(30, 60, 9, 108) == f"TargetExtr0:{hot}\r\n".encode())
			screen(t, False, hot)
			require(m.read(TOOL) == m.read(d.TOOL) == tool_word)
			require(t.send("M105") == f"T:25.00 /{hot} B:25.00 /0 B@:0 @:0\r\n".encode())
			require(not t.tap(30, 160, 9))
			screen(t, True, 50)
			duty = 0 if restart else 255
			require(t.send("M105") == f"T:25.00 /{hot} B:25.00 /0 B@:0 @:{duty}\r\n".encode())
			require(t.tap(30, 60, 9, 110) == f"TargetBed:{bed}\r\n".encode())
			screen(t, True, bed)
			require(m.read(BED) == m.read(d.BED) == bed_word and m.read(d.TOOL) == tool_word)
			report = f"T:25.00 /{hot} B:25.00 /{bed} B@:{duty} @:{duty}\r\n".encode()
			require(t.send("M105") == report)
			for _ in range(2):
				require(not t.service())
				require(t.send("M105") == report)
			t.power(duty*257, duty*257)
			require(not t.unit.writes and t.unit.eeprom == image)
		for unit in boards:
			unit.m.events.clear()


def changes(t):
	enter(t)
	m = t.m
	for step in (5, 10):
		require(not t.tap(110, 160, 9))
		require(m.read(d.UI+0x6f, 1) == step)
		t.report("25.00", "25.00", 0, 0, 0)
	require(t.send("M104 S300") == b"TargetExtr0:275\r\n")
	require(t.send("M140 S160") == b"TargetBed:110\r\n")
	for _ in range(2):
		require(not t.service())
		t.report("25.00", "25.00", 275, 110, 65535)
		screen(t, False, 180)
	require(m.cpu.mem_read(LIMITS, 8) == pack("<2I", 260, 100))

	for bed in (False, True):
		if bed:
			require(not t.tap(30, 160, 9))
			screen(t, True, 50)
			t.report("25.00", "25.00", 0, 110, 0xff00)
		# Minus uses the displayed preset, not the serial target. Plus
		# then clamps to the raw word loaded from the EEPROM.
		down = 40 if bed else 170
		maximum = 100 if bed else 260
		plus = 110 if bed else 108
		for i, (x, y, action, displayed, word) in enumerate((
			(265, 60, plus+1, down, bits(down)),
			(30, 60, plus, 0, maximum),
			(265, 60, plus+1, 0, 0),
			(30, 60, plus, 0, maximum),
			(180, 160, 1081 if bed else 1082, 0, 0),
		)):
			name = "Bed" if bed else "Extr0"
			require(t.tap(x, y, 9, action) == f"Target{name}:{displayed}\r\n".encode())
			screen(t, bed, displayed)
			require(m.read(BED if bed else TOOL) == m.read(d.BED if bed else d.TOOL) == word)
			hot_target, bed_target = (0, displayed) if bed else (displayed, 110)
			hot_duty = 255 if not bed and i < 2 else 0
			bed_duty = 255 if not bed or i < 2 else 0
			t.power(hot_duty+256*bed_duty, 0xff00 if bed and i == 2 else hot_duty+256*bed_duty)
			line = f"T:25.00 /{hot_target} B:25.00 /{bed_target} B@:{bed_duty} @:{hot_duty}\r\n"
			require(t.send("M105") == line.encode())
	for _ in range(2):
		require(not t.service())
		t.report("25.00", "25.00", 0, 0, 0)
		t.power(0, 0)


def verify(sections, entries, raw=None, offsets=None, update=False):
	record = FaultRecord(sections, entries, raw, offsets)
	first_and_second(record)
	image = profile(record)
	for angle in (0, 0xee):
		with panel(record, image, d.HEAT, f"adjust {angle}", orientation=angle) as trial:
			changes(trial)
	return record.finish(REFERENCE, update)


def self_test(sections, entries):
	return verify(sections, entries)
