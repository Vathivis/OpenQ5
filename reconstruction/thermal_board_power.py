"""Check power and filament flags, the stop screen and retained heater commands."""
from contextlib import contextmanager
from pathlib import Path

from machine import require
from sd_board_touch import FORMATS, PAUSED, RUNNING
from thermal_board_config import Field, SettingsRecord, UI, before_reader, check_names, check_values, stored
from thermal_board_display_interrupt import FaultRecord, GOOD
from thermal_board_preset import PanelTrial, ThermalDevices, d
from thermal_board_profile import check_profile as check_thermal, profile
from thermal_board_test import TIM4, h, pwm

REFERENCE = Path(__file__).with_name("thermal_board_power.tsv")
FIELDS = (
	Field("cfg_have_ups_device", 0x6df54, 0x93, 0x604, "B", "flag", 0, 0, 1),
	Field("cfg_print_over_auto_close", 0x6d990, 0x9f, 0x614, "B", "flag", 0, 0, 1),
	Field("cfg_insert_det_module", 0x6e238, 0x1e1, 0x778, "B", "flag", 0, 0, 1),
	Field("cfg_filament_det_trigger_level", 0x6e250, 0x1e2, 0x77c, "B", "flag", 0, 0, 1),
)
STATUS = 0x20009a24
PAUSE = 0x200027e8
FLAGS = 0x2000cba4
PA = 0x40010808
REPORT = b"T:25.00 /190 B:25.00 /55 B@:255 @:255\r\n"


def check_profile(directory):
	check_thermal(directory)
	check_values(directory, FIELDS)


@contextmanager
def inputs(record, image, label, values):
	settings = {f.key: v for f, v in zip(FIELDS, values)}
	image = stored(image, FIELDS, settings)
	strings = {**d.FORMATS, 0x26df4: "", 0x4b8a0: "", 0x25884: "%d/%d", 0x2582c: "%u"}
	strings.update({i: "%d/%d" if n == 2 else "%d" for i, n in FORMATS.items()})
	with d.interactive(*record.arguments, PAUSED+RUNNING, strings, 0xee, image=image) as boards:
		for unit in boards:
			ThermalDevices.watch(unit)
		t = PanelTrial(boards, record.rows, f"0\t{label}")
		t.commands = 1
		record.trials.append(t)
		for f in FIELDS:
			require(t.m.read(UI+f.ui, 1) == settings[f.key], f.key)
		require(t.send("M104 S190") == b"TargetExtr0:190\r\n")
		require(t.send("M140 S55") == b"TargetBed:55\r\n")
		require(not t.service())
		t.power(0xffff, 0)
		yield t
		require(t.send("M105") == REPORT)
		require(not t.unit.writes and t.unit.eeprom == image)
	for unit in boards:
		unit.m.events.clear()


def power_screen(record, image, enabled):
	with inputs(record, image, f"M81 {enabled}", (0, enabled, 0, 0)) as t:
		require(not t.send("M81"))
		require(t.unit.visits["q5_power_off_screen"] == enabled)
		require(not t.service())
		t.power(0xffff, 0xffff)
		t.targets(190, 55)


def begin(t, pins):
	# A foreground pass with a simulated active job. No file service is
	# requested. Device input starts the application's own SysTick clocks.
	for unit in t.boards:
		unit.m.write(STATUS, 1, 1)
		unit.m.write(PA, pins)
	require(not t.tick(0, GOOD, "inputs low"))
	return t.m.read(h.TICK)


def advance(t, initial, ms, pins=None):
	# Run the three clock domains up to the first TIM4 tick in the chosen
	# millisecond. Service every controller request on the way.
	target = ((initial-500+ms)*72000+21108)//21109
	while t.unit.clock.count[TIM4] < target:
		n = min(390-t.m.read(pwm.TICKS), target-t.unit.clock.count[TIM4])
		if pins is not None and t.unit.clock.count[TIM4]+n == target:
			for unit in t.boards:
				unit.m.write(PA, pins)
		t.tick(n)
		t.power(0xffff, 0xffff)
		t.targets(190, 55)
	require(t.m.read(h.TICK) == initial+ms)


def pending(t, index, ms):
	require(t.m.read(FLAGS+index, 1) == 1 and t.m.read(FLAGS+0x10+4*index) == ms)
	require(t.m.read(STATUS, 1) == 1 and not t.m.read(PAUSE, 1))


def outcome(t, pause):
	m = t.m
	require(m.read(STATUS, 1) == (1 if pause else 3))
	require(m.read(PAUSE, 1) == int(pause))
	require(m.read(d.PAGE, 1) == (6 if pause else 1))
	require(t.unit.visits["q5_menu_06"] == int(pause))
	require(m.read(FLAGS+1, 1) == int(pause))


def low_pa2(record, image, ups):
	with inputs(record, image, f"PA2 level UPS {ups}", (ups, 0, 1, 0)) as t:
		start = begin(t, 0x10)
		pending(t, 2, 0)
		advance(t, start, 999)
		pending(t, 2, 999)
		advance(t, start, 1000)
		outcome(t, ups)
		require(not t.m.read(FLAGS+2, 1) and not t.m.read(FLAGS+0x18))


def pulse_pa2(record, image):
	with inputs(record, image, "PA2 pulse", (1, 0, 0, 0)) as t:
		start = begin(t, 0x10)
		advance(t, start, 79)
		pending(t, 3, 79)
		advance(t, start, 80, 0x14)
		pending(t, 4, 0)
		advance(t, start, 159)
		pending(t, 4, 79)
		advance(t, start, 160)
		outcome(t, True)
		require(t.m.read(UI+0x1e0, 1) == 1)


def pa4(record, image, pulse):
	with inputs(record, image, f"PA4 trigger {pulse}", (0, 0, 1, pulse)) as t:
		start = begin(t, 4)
		end = 2000 if pulse else 1000
		advance(t, start, end-1)
		pending(t, 5+pulse, end-1)
		advance(t, start, end, 0x14 if pulse else None)
		if pulse:
			pending(t, 7, 0)
			advance(t, start, 3999)
			pending(t, 7, 1999)
			advance(t, start, 4000)
		outcome(t, True)


def verify(sections, entries, raw=None, offsets=None, update=False):
	check_names(raw, FIELDS)
	record = SettingsRecord(sections, entries, raw, offsets)
	values = {f.key: f.sample for f in FIELDS}
	changes = tuple((f.ui, f.packed(f.sample)) for f in FIELDS)
	t = record.boot("input", updates=changes)
	before_reader(t, FIELDS, {f.key: f.default for f in FIELDS}, False)
	for f in FIELDS:
		require(t.m.read(UI+f.ui, 1) == 1 and not t.unit.eeprom[f.cell])
	t = record.boot("restored", stored(t.unit.eeprom, FIELDS, values), fill=0xff)
	before_reader(t, FIELDS, values, True)
	require(not t.unit.calls["nv_write"])
	display = FaultRecord(*record.arguments)
	image = profile(display)
	for flag in (0, 1):
		power_screen(display, image, flag)
		low_pa2(display, image, flag)
		pa4(display, image, flag)
	pulse_pa2(display, image)
	record.rows.extend(display.rows[1:])
	record.trials.extend(display.trials)
	return record.finish(REFERENCE, update)


def self_test(sections, entries):
	return verify(sections, entries)
