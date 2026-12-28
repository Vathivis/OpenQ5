"""Bound the current, fan, serial and Wi-Fi settings evidence."""
from pathlib import Path
import re
from struct import pack

from machine import require
from thermal_board_config import Field, SettingsRecord, UI, before_reader, check_names, check_values, match
from thermal_board_preset import FaultRecord, PanelTrial, d, panel, profile
from thermal_board_profile import check_profile as check_thermal
from thermal_board_test import ROOM, TIM4, h, pwm

REFERENCE = Path(__file__).with_name("thermal_board_serial.tsv")
WIFI = Field("cfg_enble_wifi", 0x6e3dc, 0x219, 0x5c1, "B", "menu flag", 0, 0, 1)
CURRENT = ("CURRENT_VREF_XY", "CURRENT_VREF_Z", "CURRENT_VREF_E")
BAUD = 0x20000cd0
BRR = ((0x40004808, 312), (0x40013808, 625))
FAN_START = 0x2000a22a
FAN_SET, FAN_CLEAR = 0x40010c10, 0x40010c14


def check_profile(directory):
	from sd_profile import read_config

	check_thermal(directory)
	check_values(directory, (WIFI,))
	settings = {}
	for line in read_config(directory).splitlines():
		if line.startswith(b">"):
			key, value = re.split(rb"[:\s]+", line[1:].partition(b"#")[0].strip(), maxsplit=1)
			settings[key.decode("ascii")] = value
	for key in CURRENT:
		require(settings[key] == b"1000", key)
	require(not any(re.search("fan|baud|uart", key, re.I) for key in settings))


def startup(t, baud, field, wifi):
	m = t.m
	require(m.read(UI+0x21c) == field and m.read(BAUD) == baud)
	require(m.read(UI+WIFI.ui, 1) == wifi)
	require(t.unit.visits["q5_wifi_startup"] == 1 and t.unit.visits["q5_serial_start"] == 2)
	require(t.unit.interrupts["systick_irq"] == 500)
	for addr, value in BRR:
		require(("write", addr, 2, value) in m.events and m.read(addr, 2) == value)
	require(m.read(h.DERIVED+0x31, 1) == 3)
	require(f"EPR:2 75 {baud} Baudrate\r\n".encode() in t.send("M205"))


def currents(t):
	image = bytes(t.unit.eeprom)
	config = t.m.cpu.mem_read(h.CONFIG, 0x15c)
	for cmd in ("M350 S16", "M907 X900 Y950 Z850 E1000", "M908 P1 S60", "M909", "M910"):
		before = t.unit.visits["q5_dispatch_m"]
		require(not t.send(cmd) and t.unit.visits["q5_dispatch_m"] == before+1)
		require(t.unit.eeprom == image and t.m.cpu.mem_read(h.CONFIG, 0x15c) == config)
		require(not any(e[0] == "write" and e[1] not in (
			0x40010810, 0x40010814, 0x40004800, 0x40004804, 0x40003800, 0x4000380c, 0x40003000)
			for e in t.m.events))


def fan_events(t):
	return [e[1] for e in t.m.events if e[0] == "write" and e[1] in (FAN_SET, FAN_CLEAR) and e[3] == 2]


def fan(t):
	# A low fan request starts an eight-interval boost. A following
	# M107 clears the request immediately while the pin can remain high.
	m = t.m
	require(t.send("M106 S33") == b"Fanspeed:33\r\n")
	require(m.read(FAN_START, 1) == 8 and m.read(h.DUTY+3, 1) == 33)
	require(not t.control(ROOM, ROOM) and fan_events(t) == [FAN_SET, FAN_SET])
	require(t.send("M107") == b"Fanspeed:0\r\n")
	require(not m.read(h.DUTY+3, 1) and m.read(pwm.LATCH+3, 1) == 33)
	for remaining in range(6, -1, -1):
		require(not t.control(ROOM, ROOM))
		require(not fan_events(t) and m.read(FAN_START, 1) == remaining)
		require(not m.read(pwm.LATCH+3, 1))
	require(t.unit.clock.count[TIM4] == 3120)
	require(not PanelTrial.tick(t, 208) and not fan_events(t))
	require(not PanelTrial.tick(t, 1) and fan_events(t) == [FAN_CLEAR])
	require(t.unit.clock.count[TIM4] == 3329)
	require(t.send("M106 S128") == b"Fanspeed:128\r\n" and not m.read(FAN_START, 1))
	require(not PanelTrial.tick(t, 256) and fan_events(t) == [FAN_SET])
	require(not PanelTrial.tick(t, 128) and fan_events(t) == [FAN_CLEAR])
	require(t.send("M107") == b"Fanspeed:0\r\n")
	require(not m.read(h.DUTY, 4))


def settings_screen(record):
	display = FaultRecord(*record.arguments)
	image = bytearray(profile(display))
	for flag in (0, 1):
		image[WIFI.cell] = flag
		with panel(display, bytes(image), d.SETTINGS, f"wireless menu {flag}") as t:
			require(t.m.read(UI+WIFI.ui, 1) == flag and t.unit.visits["q5_wifi_startup"] == 1)
			before = t.unit.visits["q5_widget_id"]
			require(not t.tap(180, 125, 12))
			require(t.unit.visits["q5_menu_12"] == 1 and t.unit.visits["q5_widget_id"] == before+flag)
	record.rows.extend(display.rows[1:])
	record.trials.extend(display.trials)


def verify(sections, entries, raw=None, offsets=None, update=False):
	check_names(raw, (WIFI,))
	if raw is not None:
		for key in CURRENT:
			require(key.encode() not in raw[0x8000:], key)
		match(raw, 0x4949c, b"bmp_wifi.bin\0", "menu resource")
		match(raw, 0x494ac, b"bmp_fan.bin\0", "fan resource")
	record = SettingsRecord(sections, entries, raw, offsets)
	t = record.boot("input", updates=((0x21c, pack("<I", 9600)), (WIFI.ui, b"\x01")))
	before_reader(t, (WIFI,), {WIFI.key: 0}, False)
	match(t.unit.pre_reader, 0x21c, pack("<I", 115200), "default rate")
	startup(t, 115200, 9600, 1)
	currents(t)
	t.send("M206 T2 P75 S57600")
	require(t.m.read(BAUD) == 57600)
	for addr, value in BRR:
		require(t.m.read(addr, 2) == value)
	require(b"EPR:2 75 57600 Baudrate\r\n" in t.send("M205"))
	image = bytes(t.unit.eeprom)
	require(image[WIFI.cell] == 0)
	t = record.boot("saved", image, fill=0xff)
	require(not t.unit.calls["nv_write"])
	before_reader(t, (WIFI,), {WIFI.key: 0}, True)
	startup(t, 57600, 115200, 0)
	t.send("M502")
	require(t.m.read(BAUD) == 115200)
	t.send("M501")
	require(t.m.read(BAUD) == 57600 and t.unit.eeprom == image)
	fan(t)
	require(t.unit.eeprom == image)
	settings_screen(record)
	return record.finish(REFERENCE, update)


def self_test(sections, entries):
	return verify(sections, entries)
