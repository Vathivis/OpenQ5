"""Trace persistent settings requests made before a later file fault."""
from struct import pack, pack_into

import unicorn as uc
from unicorn import arm_const as arm

from board_link import CONFIG_FILE, CONSTRUCTOR
from grid_service_test import Independent, MIRROR, NAMES, PATH, Profile, UI, Volume, bits, card
from machine import REGS, require
from sd_blocks import LOCKS, VOLUME, VOLUMES
from settings_fault_test import LINE, READ
from thermal_board_axes import checksum
from thermal_board_gains import MODES
from thermal_pid_restart_test import HEATERS
from thermal_provider_fields import entry

CARDS = ((1000, 1), (7000, 2), (70000, 2))
EARLY = b">cfg_multiple_language 0\n>cfg_set_pla_bed_temp 65\n>cfg_G33_delta_radius 93\n"
OFFSET = b">EXT1_X_OFFSET 2.25\n"
TEMP = b">message_version:Thermal\n>MIN_EXTRUDER_TEMP 180\n"
FIX = (b">cfg_multiple_language 1\n>cfg_set_pla_bed_temp 60\n>cfg_G33_delta_radius 91\n"
	b">EXT1_X_OFFSET 0\n>MIN_EXTRUDER_TEMP 175\n>message_version:Fixed\n")
LATE = b">cfg_set_pla_bed_temp 41\n>message_version:Late\n"
FAULTS = ("zero", "length", "second")


def damaged(early, fault):
	if fault == "zero":
		return early+b"#bad\0line\n"+LATE
	if fault == "length":
		return early+b"#"*740+b"\n"+LATE
	require(fault == "second" and len(early) < 510)
	return early.ljust(511, b" ")+b"\n"+LATE


def values(b, multi, bed, radius, offset, minimum):
	m = b.m
	require(m.read(UI+0x1ed, 1) == multi and m.read(UI+0x64) == bits(bed))
	require(m.read(UI+0x374) == radius and m.read(UI+0x350) == bits(offset))
	require(m.read(UI+0x27c) == bits(minimum))


def writes(b):
	return [e for e in b.m.events if e[0] in ("nv_write", "spi")]


def apply(image, events):
	expected = bytearray(image)
	for name, at, data in events:
		if name == "nv_write":
			expected[at:at+len(data)] = data
	return expected


def start(sections, entries, fmt, chip, data, fault=None):
	clusters, kind = fmt
	fs, cluster = card(Independent(sections, entries), clusters, kind, data)
	blocks = fs.disks[0].blocks.copy()
	b = Profile(sections, entries, chip, False)
	b.attach_card(Volume(clusters, 1, 0), kind, blocks, False)
	if fault == "second":
		b.disk.fail = (False, fs.data+cluster-1)
	if fault:
		pc = entry("openq5_settings_fault")
		status = READ if fault == "second" else LINE
		try:
			b.start(0x5a)
		except AssertionError as error:
			require(isinstance(error.__cause__, uc.UcError) and error.__cause__.errno == uc.UC_ERR_INSN_INVALID,
				fault, error, error.__cause__)
			require(b.u.reg_read(arm.UC_ARM_REG_PC) == pc and b.m.read(pc, 2) >> 8 == 0xde)
			require(b.u.reg_read(REGS[0]) == status, fault)
		else:
			raise AssertionError("Expected settings fault", fault)
		require(b.stages == [CONSTRUCTOR, CONFIG_FILE] and b.opens == [(PATH, 1)])
		require(b.visits["q5_file_close"] == 1 and not b.calls["spi_read"])
		require(not any(b.visits["q5_"+name] for name in ("derive_config", "init_heater_channels",
			"settings_init", "serial_start", "printer_setup", "init_timers", "main_loop", "receive_commands")))
		if fault == "second":
			require(b.disk.transfers[-1] == (*b.disk.fail, 1, True))
	else:
		b.start(0x5a)
		require(b.opens == [(name, 1) for name in (PATH, *NAMES)])
		require(b.calls["spi_read"] == 3 and b.visits["q5_init_timers"] == 1)
	require(b.disk.blocks == fs.disks[0].blocks and b.m.read(VOLUMES+4) == VOLUME)
	require(not b.m.read(LOCKS) and not b.m.read(LOCKS+12))
	require(b.u.mem_read(MIRROR, 2048) == b.eeprom)
	return b


def managers(b, modes):
	for cell, heater, mode in zip(MODES, HEATERS, modes, strict=True):
		require(b.eeprom[cell] == b.m.read(heater+3, 1) == mode)
	require(b.eeprom == checksum(b.eeprom))


def seed(sections, entries, fmt):
	b = start(sections, entries, fmt, bytes(2048), None)
	for cell in MODES:
		b.send(b"M206 T0 P%d S1\n" % cell)
		require(b"SelectExtruder:0" in b.uart[-1])
	managers(b, (1, 1))
	chip = bytes(b.eeprom)
	repeat = start(sections, entries, fmt, chip, None)
	require(not writes(repeat) and repeat.eeprom == chip)
	managers(repeat, (1, 1))
	values(repeat, 1, 50, 80, 0, 150)
	return chip


def failed(sections, entries, fmt, image, offset, fault):
	data = damaged(EARLY+(OFFSET if offset else b"")+TEMP, fault)
	b = start(sections, entries, fmt, image, data, fault)
	values(b, 0, 65, 93, offset, 180)
	events = [("nv_write", 0x7a4, b"\x00"), ("nv_write", 0x5b8, pack("<I", 65)),
		("nv_write", 0x7e1, pack("<I", 93))]
	if offset:
		events.append(("nv_write", 0x7b8, pack("<f", offset)))
	events.append(("spi", 0x111a, b"Thermal\0"))
	require(writes(b) == events and b.calls["spi_write"] == 1, fault, writes(b))
	require(b.eeprom == apply(image, events) == checksum(b.eeprom))
	return bytes(b.eeprom)


def missing(sections, entries, fmt, image, offset):
	b = start(sections, entries, fmt, image, None)
	values(b, 0, 65, 93, offset, 150)
	require(not b.calls["spi_write"])
	require(b.visits["q5_settings_load"] == int(not offset) and b.visits["q5_settings_store"] == int(bool(offset)))
	if offset:
		# 2.25 mm at the factory scale of 78.74 steps/mm.
		events = writes(b)
		require(len(events) == 136 and events[0] == ("nv_write", 331, pack("<I", 177)), events[:3])
		expected = bytearray(image)
		pack_into("<I", expected, 331, 177)
		expected[216], expected[106] = 3, 0
		require(b.eeprom == checksum(expected))
		managers(b, (3, 0))
	else:
		require(not writes(b) and b.eeprom == image)
		managers(b, (1, 1))
	return bytes(b.eeprom)


def repaired(sections, entries, fmt, image):
	b = start(sections, entries, fmt, image, FIX)
	values(b, 1, 60, 91, 0, 175)
	events = [("nv_write", 0x7a4, b"\x01"), ("nv_write", 0x5b8, pack("<I", 60)),
		("nv_write", 0x7e1, pack("<I", 91)), ("nv_write", 0x7b8, bytes(4)), ("spi", 0x111a, b"Fixed\0")]
	require(writes(b) == events and b.eeprom == apply(image, events))
	require(b.visits["q5_settings_load"] == 1 and not b.visits["q5_settings_store"])
	managers(b, (1, 1))


def verify(sections, entries, directory=None):
	for fmt in CARDS:
		chip = seed(sections, entries, fmt)
		for offset in (0, 2.25):
			for fault in FAULTS:
				saved = failed(sections, entries, fmt, chip, offset, fault)
				missing(sections, entries, fmt, saved, offset)
				repaired(sections, entries, fmt, saved)
	count = 2*len(CARDS)*len(FAULTS)
	return dict(seed=2*len(CARDS), stopped=count, missing=count, reset_modes=count//2, repaired=count)
