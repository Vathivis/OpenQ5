"""Check both raw and converted readings and the SPI2 bus sequence."""
from itertools import product
from random import Random
from struct import pack

import unicorn
from unicorn import arm_const as arm

from machine import DATA, EXIT, FLASH, SP, SRAM, require

BED = 0x200016cc
FILTERED = 0x2000cd84
CHANNELS = 0x2000a5b8
SPI = 0x40003800
CURVES = (1, 2, 3, 4, 8, 9, 10, 11, 12, 13, 14)
ABSENT = (5, 6, 7, 50, 51, 52)


def digital(pair):
	for channel, frame in product((0, 1, 2, 3, 255), (0, 1, 0x10000, 0x20000, 0x40000, 0x7ffc0000,
			0x80000000, 0xfffc0000, 0x80010000, 0xffffffff, 0x3c3cf00f)):
		pair.write(BED + 1, bytes([102, channel]))
		active = channel in (1, 2)
		if active:
			pair.feed(SPI + 8, [0, 2, 0, 1]*4)
			pair.feed(SPI + 12, frame.to_bytes(4, "big"))
		pair.call("read_temperature", BED)
		events = pair.original.events
		if active:
			select = 0x42230194 + 4*(channel-1)
			require(events[0] == ("write", select, 4, 0))
			require(events[-1] == ("write", select, 4, 1))
			require(events.count(("write", SPI + 12, 2, 255)) == 4)
		else:
			require(not events)
		quarters = int.from_bytes(frame.to_bytes(4, "big"), "big", signed=True) >> 18
		expected = (20000 if frame & 0x10000 else quarters) if active else 0
		require(pair.original.read(BED + 4, 2) == expected & 65535)
		require(pair.original.cpu.mem_read(BED + 8, 4) == pack("<f", expected/4))

	# Fail each individual byte in turn. The other transfers still run.
	for byte, receive in product(range(4), (0, 1)):
		pair.write(BED + 1, bytes([102, 2]))
		wait = [2] + [0]*501 if receive else [0]*501
		pair.feed(SPI + 8, [2, 1]*byte + wait + [2, 1]*(3-byte))
		pair.feed(SPI + 12, [12, 34, 56])
		pair.call("read_temperature", BED)


def verify(pair):
	rng = Random(0x30154)
	pair.reset(rng.randbytes(65536))
	for kind, enabled in product(range(256), (0, 3)):
		if kind in ABSENT or kind == 102:
			continue
		pair.write(CHANNELS, enabled, 1)
		pair.write(BED + 1, bytes([kind, 2]))
		pair.write(BED + 4, rng.randbytes(8))
		pair.write(FILTERED, rng.randbytes(6))
		pair.call("read_temperature", BED)
	for kind in (*CURVES, 0, 60, 61, 62, 97, 98, 99, 100, 101, 103):
		for raw in [0, 1, 2, 3, 4, 5, 3800, 3900, 4091, 4092, 4093, 4094, 4095, 4096,
				0x7fff, 0x8000, 0x8ffc, 0x8ffd, 0xffff, *range(0, 4096, 31)]:
			slot = rng.randrange(3)
			pair.write(BED + 1, bytes([kind, slot]))
			pair.write(FILTERED + 2*slot, raw, 2)
			pair.call("read_temperature", BED)
	digital(pair)


def verify_curves(pair):
	pair.reset()
	pair.write(CHANNELS, 1, 1)
	for kind in CURVES:
		pair.write(BED + 1, bytes([kind, 0]))
		for adc in range(4096):
			pair.write(FILTERED, adc, 2)
			pair.call("read_temperature", BED)


def check_absent(pair):
	"""Stop stock before either zero-address table load. Do not count as returns."""
	for kind, enabled in product(ABSENT, (0, 1)):
		pair.reset()
		pair.write(BED + 1, bytes([kind, 0]))
		pair.write(CHANNELS, enabled, 1)
		pair.write(FILTERED, 1654, 2)
		pair.write(BED + 4, 99, 2)
		pair.write(BED + 8, pack("<f", 27.5))
		stop = FLASH + (0x30396 if kind < 50 else 0x30428)
		for m in pair.machines:
			u = m.cpu
			u.context_restore(m.initial)
			u.reg_write(arm.UC_ARM_REG_SP, SP)
			u.reg_write(arm.UC_ARM_REG_LR, EXIT | 1)
			u.reg_write(arm.UC_ARM_REG_R0, BED)
			if m is pair.original:
				u.emu_start(FLASH + 0x30155, stop, count=1000)
				require(u.reg_read(arm.UC_ARM_REG_PC) == stop and u.reg_read(arm.UC_ARM_REG_R2) == 0)
			else:
				try:
					u.emu_start(pair.entries["q5_read_temperature"] | 1, EXIT, count=1000)
				except unicorn.UcError as error:
					require(error.errno == unicorn.UC_ERR_INSN_INVALID, error)
					pc = u.reg_read(arm.UC_ARM_REG_PC)
					require(u.mem_read(pc, 2)[1] == 0xde, "Expected Thumb UDF", hex(pc))
				else:
					raise AssertionError("Unexpected temperature from a missing curve")
		require(pair.original.cpu.mem_read(SRAM, DATA) == pair.rewrite.cpu.mem_read(SRAM, DATA))
	pair.reset()
