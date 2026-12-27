"""Check ADC registers, channel field placement, calibration polling and DMA setup."""
from itertools import product
from random import Random
from struct import pack

from machine import FLASH, require

ADC1, ADC2, ADC3 = 0x40012400, 0x40012800, 0x40013c00
CONFIG = 0x20006200
CHANNELS = 0x2000a5b8
MASK = 0x2000b958


def setup(pair, reset_delay, calibration_delay):
	# Only the ADC side effects of calibration are supplied by the test.
	run = 0xe0103
	pair.feed(ADC1 + 8, [0, 0xe0002, 0xe0102, run] + [run | 8]*reset_delay
		+ [run, run] + [run | 4]*calibration_delay + [run, run])


def check_start(pair):
	writes = [e for e in pair.original.events if e[0] == "write"]
	require(("write", 0x40020010, 4, ADC1 + 0x4c) in writes)
	require(("write", 0x40020014, 4, 0x2000ce30) in writes)
	require(("write", 0x4002000c, 4, 4) in writes)
	require(("write", 0x40020008, 4, 0x5a1) in writes)
	require(("write", ADC1 + 0x34, 4, 11 | 12 << 5 | 10 << 10 | 13 << 15) in writes)
	require(("write", ADC1 + 8, 4, 0x5e0103) in writes)


def stalled(pair):
	# Compare the same register prefix despite different instruction counts.
	# A stuck reset or calibration must not reach the software start write.
	key = "q5_init_adc_dma"
	for flag in (8, 4):
		pair.reset()
		if flag == 4:
			pair.feed(ADC1 + 8, [0, 0xe0002, 0xe0102, 0xe0103, 0xe0103, 0xe0103] + [0xe0107]*30000)
		for m, pc in zip(pair.machines, (FLASH + pair.offsets[key], pair.entries[key])):
			try:
				m.run(pc, (), list(range(13)), 0, 30000, 0)
			except AssertionError as error:
				require(error.args[0] == "Function did not return", error)
			else:
				raise AssertionError("Unexpected ADC start", flag)
			require(m.events[-100:] == [("read", ADC1 + 8, 4, 0xe0103 | flag)]*100)
			require(("write", ADC1 + 8, 4, 0x5e0103) not in m.events)
			if flag == 4:
				require(set(m.inputs[ADC1 + 8]) == {0xe0107})
			m.inputs.clear()
		require(pair.original.events[:150] == pair.rewrite.events[:150])
	pair.reset()


def verify(pair):
	rng = Random(0x4d8f8)
	pair.reset(rng.randbytes(65536))
	for base, initial in product((ADC1, ADC2, ADC3, 0x40012000), (0, 0xaaaaaaaa, 0xffffffff)):
		pair.write(0x4002100c, initial)
		pair.call("adc_reset", base)
		require(len(pair.original.events) == (0 if base == 0x40012000 else 4))
		if base not in (ADC1, ADC2, ADC3):
			continue
		for mode, count in product((0, 1, 2, 127, 128, 255), (0, 1, 4, 16, 17, 255)):
			for reg in (4, 8, 44):
				pair.write(base + reg, initial)
			pair.write(CONFIG, pack("<Ibb2xIIB", rng.getrandbits(32), mode-128, 127-mode,
				rng.getrandbits(32), rng.getrandbits(32), count))
			pair.call("adc_configure", base, CONFIG)
		for name, enable in product(("adc_enable", "adc_dma_enable", "adc_software_start"), (0, 1, 2, -1)):
			pair.write(base + 8, initial)
			pair.call(name, base, enable)
		for start, check, flag in (("adc_reset_calibration", "adc_reset_pending", 8),
				("adc_calibrate", "adc_calibration_pending", 4)):
			pair.write(base + 8, initial)
			require(pair.call(check, base, results=1) == bool(initial & flag))
			pair.call(start, base)
			require(pair.call(check, base, results=1) == 1)
	for channel, rank in product((*range(19), -1, 31, 255), (*range(18), -1, 250)):
		for reg in (12, 16, 44, 48, 52):
			pair.write(ADC1 + reg, rng.getrandbits(32))
		pair.call("adc_channel", ADC1, channel, rank, rng.choice((0, 1, 5, 7, 8, 255)))

	pair.reset()
	for reset, calibration in product((0, 1, 19, 127), repeat=2):
		setup(pair, reset, calibration)
		pair.call("init_adc_dma")
		check_start(pair)
	# Exercise the stack from the history setup through both shared drivers.
	hooks = [m.trace_writes(0x2000b7cc, 400) for m in pair.machines]
	try:
		for n, initial in product(range(10), (0, 0x10000001, 0xffffffff)):
			pins = [1, 2, 0, 3, 31, 32, 255, 4, 4][:n]
			pair.write(CHANNELS, n, 1)
			pair.write(0x2000cdcc, bytes(pins) + b"\0")
			pair.write(MASK, initial)
			setup(pair, n, n//2)
			pair.call("init_adc_history")
			check_start(pair)
			for pin in pins:
				initial |= (1 << pin) & 0xffffffff
			require(pair.original.read(MASK) == initial)
	finally:
		for m, hook in zip(pair.machines, hooks):
			m.cpu.hook_del(hook)
	stalled(pair)
