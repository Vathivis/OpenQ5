"""An effective direction byte must be Boolean on either protected single-tool link."""
from collections import Counter
from contextlib import ExitStack
from struct import pack

import unicorn as uc
from unicorn import arm_const as arm

from board_link import CONFIG_FILE, CONSTRUCTOR
from cold_start import ColdBoard, Panel, outputs_off, profile_volume, report
from grid_service_test import Profile
from machine import REGS, require
from profile_provider_test import CONFIG, MIRROR, PATH
from sd_blocks import LOCKS
from sd_board_irq import InterruptBoard
from simulated_stop_test import PROFILE_DATA

KEYS = (b"INVERT_X_DIR", b"INVERT_Y_DIR", b"INVERT_Z_DIR", b"EXT0_INVERSE")
DEFAULT = bytes((1, 0, 1, 1))
RADIUS = pack("<I", 88)


def line(key, value):
	return b">"+key+b" "+str(value).encode()+b"\n"


def directions(values):
	return b"".join(line(key, value) for key, value in zip(KEYS, values, strict=True))


class Ordinary(Profile, InterruptBoard):
	pass


def normal(sections, entries):
	# Control for the unmodified comparisons. The parser stores all eight bits.
	for value in (0, 1, 2, 255):
		expected = bytes([value])*4
		v, _ = profile_volume(sections, entries, 7000, PROFILE_DATA+directions(expected))
		b = Ordinary(sections, dict(entries), bytes(2048), True)
		b.attach_irq(v, 2, dict(v.blocks))
		b.request = False
		b.start(0x5a)
		require(b.u.mem_read(CONFIG+0x76, 4) == expected and b.eeprom[0x7e1:0x7e5] == RADIUS)
		require(b.disk.blocks == v.blocks and not b.registered)
		b.check()
	return dict(accepted=4)


def cases():
	for index, key in enumerate(KEYS):
		for value in (2, 255):
			expected = bytearray(DEFAULT)
			expected[index] = value
			yield line(key, value), expected, 9
	for value in (0, 1):
		expected = bytes([value])*4
		yield directions(expected), expected, 0
	mixed = bytes((0, 1, 0, 1))
	yield directions([255]*4)+directions(mixed).rstrip(), mixed, 0
	yield b"# >INVERT_X_DIR 255\n>INVERT_Y_DIR 0 # >INVERT_Z_DIR 2\n", DEFAULT, 0
	# The second tool has no active pin in the single-tool profile.
	yield line(b"EXT1_INVERSE", 255), DEFAULT, 0
	yield line(KEYS[0], 0)+line(KEYS[0], 2), bytes((2, 0, 1, 1)), 9
	# A previous sensor failure still takes priority.
	yield line(KEYS[0], 2)+line(b"HEATED_BED_SENSOR_TYPE", 0), bytes((2, 0, 1, 1)), 7


def verify(sections, entries):
	counts = Counter()
	for i, (tail, expected, code) in enumerate(cases()):
		clusters, fill = ((1024, 0), (7000, 0x5c), (70000, 0xff))[i%3]
		# Every profile stages radius 88 before the direction fields.
		data = PROFILE_DATA+(b">message_version:test\n" if code else b"")+tail
		v, _ = profile_volume(sections, entries, clusters, data)
		b = ColdBoard(sections, dict(entries), bytes(2048))
		with ExitStack() as stack:
			b.connect(stack, Panel(), v, dict(v.blocks), False)
			stack.enter_context(b.watch_memory(fill))
			try:
				b.start(fill)
			except AssertionError as error:
				if not code or not isinstance(error.__cause__, uc.UcError) or error.__cause__.errno != uc.UC_ERR_INSN_INVALID:
					raise
				fault = b.names["openq5_settings_fault"] & ~1
				require(b.u.reg_read(arm.UC_ARM_REG_PC) == fault and b.m.read(fault, 2) >> 8 == 0xde)
				require(b.u.reg_read(REGS[0]) == code and b.stages == [CONSTRUCTOR, CONFIG_FILE], tail)
				require(b.opens == [(PATH, 1)] and b.visits["q5_file_close"] == 1)
				require(not any(b.visits["q5_"+n] for n in ("spi_write", "derive_config", "init_heater_channels",
					"serial_start", "printer_setup", "init_timers", "main_loop")))
				require(b.eeprom == b.before_profile and b.u.mem_read(MIRROR, 2048) == b.before_profile)
				require(b.eeprom[0x7e1:0x7e5] != RADIUS and b.m.read(CONFIG+0x158) == 88)
				counts["profile" if code == 9 else "sensor"] += 1
			else:
				require(not code and b.stages == [1, 2, 3, 4], tail)
				require(b.eeprom[0x7e1:0x7e5] == RADIUS and b.u.mem_read(MIRROR+0x7e1, 4) == RADIUS)
				if b"EXT1_INVERSE" in tail:
					require(b.m.read(CONFIG+0x7a, 1) == 255)
				report(b, b"M105\n", b"T:0.00 /0 B:0.00 /0 B@:0 @:0\r\n")
				b.check()
				counts["accepted"] += 1
			require(b.u.mem_read(CONFIG+0x76, 4) == expected, tail, b.u.mem_read(CONFIG+0x76, 4))
			require(b.disk.blocks == v.blocks and all(not row[0] for row in b.disk.transfers))
			require(not b.m.read(LOCKS) and not b.m.read(LOCKS+12))
			outputs_off(b)
			counts["irqs"] += len(b.served)
	return dict(counts)
