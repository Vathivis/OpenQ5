"""Reach the unchanged sensor guard from an actual replacement profile."""
from struct import pack

import unicorn as uc
from unicorn import arm_const as arm

from grid_service_test import UI, boot
from machine import FLASH, REGS, require
from thermal_board_test import ROOM, TIM4, ThermalBoard, bits, h, link, pwm
from thermal_missing_sensor_test import HEATERS
from thermal_sensor_test import ABSENT

KEYS = ("EXT0_TEMPSENSOR_TYPE", "EXT1_TEMPSENSOR_TYPE", "HEATED_BED_SENSOR_TYPE")
ACTIVE = ((0, 1, 1), (1, 2, 1), (2, 1, 1), (2, 2, 1))
DISABLED = ((1, 1, 1), (2, 1, 0), (2, 2, 0))
SAMPLES = (744, 12, ROOM)
VALUES = (170, 500-12*200/92, 25)


def start(sections, entries, channel, tools, bed, code):
	# A complete line through the OpenQ5 reader. Do not patch live
	# records, create an address-zero mapping or request heat.
	profile = (f">NUM_EXTRUDER {tools}\n>HAVE_HEATED_BED {bed}\n"
		f">{KEYS[channel]} {code}\n").encode()
	b = boot(sections, entries, profile, delta=False)
	m = b.m
	require(all(start >= FLASH+0x8000 for start, _, _ in b.u.mem_regions()))
	require(m.read(UI+0x221+channel, 1) == code and b.eeprom[0x670+4*channel] == 1)
	require(m.read(UI+0x290, 1) == tools and m.read(UI+0x291, 1) == bed)
	active = list(range(tools))+([2] if bed else [])
	require(m.read(h.DERIVED+0x14, 1) == m.read(h.DERIVED+0x34, 1) == len(active))
	for slot, index in enumerate(active):
		heater = HEATERS[index]
		require(m.read(h.TABLE+4*slot) == heater)
		require(m.read(heater+1, 1) == (code if index == channel else 1))
		require(m.read(heater+2, 1) == slot and not m.read(heater+4, 12))
	b.send(b"M105\n")
	require(b.uart[-1].startswith(b"M105\nok 0\r\nT:0.00 /0"))
	return b, active


def run(b, forbidden):
	m = b.m
	read = b.entries["q5_read_temperature"]
	calls = []

	def entered(u, pc, width, arg):
		calls.append(u.reg_read(REGS[0]))

	b.at(read, entered)
	b.u.ctl_flush_tb()
	if forbidden:
		end = min(addr for addr in b.entries.values() if addr > read)
		try:
			ThermalBoard.elapsed(b, 744, ROOM)
		except AssertionError as error:
			require(isinstance(error.__cause__, uc.UcError) and error.__cause__.errno == uc.UC_ERR_INSN_INVALID,
				error, error.__cause__)
			pc = b.u.reg_read(arm.UC_ARM_REG_PC)
			require(read <= pc < end and m.read(pc, 2) >> 8 == 0xde, hex(pc))
		else:
			raise AssertionError("Missing sensor table did not stop the reader")
	else:
		ThermalBoard.elapsed(b, 744, ROOM)
	require(b.clock.count[TIM4] == 390 and link.pulses(m.events) == (0, 0, 0, 0))
	return calls


def check(sections, entries, case, code):
	channel, tools, bed = case
	b, active = start(sections, entries, channel, tools, bed, code)
	forbidden = channel in active
	expected = active[:active.index(channel)+1] if forbidden else active
	m = b.m
	before = bytes(b.eeprom), b.calls["nv_write"], len(b.disk.transfers)
	calls = run(b, forbidden)
	require(calls == [HEATERS[index] for index in expected])
	require(before == (bytes(b.eeprom), b.calls["nv_write"], len(b.disk.transfers)))
	filtered = b"".join(pack("<H", SAMPLES[index]) for index in active)
	require(b.u.mem_read(pwm.FILTERED, 6) == filtered.ljust(6, b"\0"))
	for index, heater in enumerate(HEATERS):
		if index not in expected:
			require(not m.read(heater+4, 8))
			continue
		raw = SAMPLES[index] if index == channel and code >= 50 else 4092-SAMPLES[index]
		require(m.read(heater+4, 2) == raw)
		require(m.read(heater+8) == (0 if index == channel else bits(VALUES[index])))
		require(not m.read(heater+12))
	# The second valid tool receives ADC 12 in this fixture. It records
	# one range error before the bed conversion. It is not a guard failure.
	require(m.read(h.ERRORS, 1) == int(1 in expected and channel != 1))
	require(not m.read(h.DUTY, 3) and not m.read(pwm.LATCH, 3))
	require(not any(e[0] == "write" and e[1] == port and e[3] & bit
		for port, bit in pwm.PORTS[:3] for e in m.events))


def verify(sections, entries, directory=None):
	for code in ABSENT:
		for case in ACTIVE+DISABLED:
			check(sections, entries, case, code)
	return dict(guarded=len(ACTIVE)*len(ABSENT), inactive=len(DISABLED)*len(ABSENT))
