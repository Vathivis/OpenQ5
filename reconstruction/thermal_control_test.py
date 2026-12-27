"""Check stock heater service, shared fault counter, shutdown and sampled feedback."""
from itertools import product
from random import Random
from struct import pack, unpack

import unicorn

from machine import require
import reports

CONFIG = 0x2000a448
DERIVED = 0x2000a5a4
TABLE = 0x20001724
TOOLS = 0x20001324
BED = 0x200016cc
FIRST = TOOLS + 0x30
ERRORS = TABLE + 0x20
TUNE = TABLE + 0x21
MOTION = 0x20002024
DEBUG = 0x20002027
TICK = 0x2000ce74
DUTY = 0x2000ce08
NOTICE = 0x2000a320


def f(value):
	return pack("<f", value)


def single(value):
	return unpack("<f", f(value))[0]


def heater(pair, address, channel, current, target, mode=1, flags=0):
	# Type 101 leaves the supplied current temperature unchanged.
	# This exercises the real measurement entry with a controlled value.
	pair.write(address, bytes([channel, 101, channel, mode]))
	pair.write(address + 8, pack("<ffIf", current, target, 0, 0.0))
	pair.write(address + 0x18, bytes([160, 30]))
	pair.write(address + 0x1c, pack("<fff", 14.2, 0.5, 5.0))
	pair.write(address + 0x28, 237, 1)
	pair.write(address + 0x2c, pack("<ff", 500.0, -40.0))
	pair.write(address + 0x34, 0, 1)
	pair.write(address + 0x38, pack("<4f", 100, 105, 110, 115))
	pair.write(address + 0x48, flags, 1)
	pair.write(address + 0x4c, pack("<IfI", 0, current, 60000))
	pair.write(TABLE + 4*channel, address)
	pair.write(DUTY + channel, 71, 1)


def setup(pair, tools=1, bed=0, buffered=True):
	pair.reset()
	reports.configure(pair, buffered)
	pair.write(CONFIG + 0x74, bytes([tools, bed]))
	pair.write(CONFIG + 0x64, pack("<ff", 260, 110))
	pair.write(DERIVED + 0x34, tools + bed, 1)
	pair.write(TUNE, 255, 1)
	pair.write(TICK, 60001)
	pair.write(MOTION + 1, 64, 1)
	for i in range(tools):
		pair.write(TOOLS + 0x9c*i + 0x90, 211, 1)
		heater(pair, FIRST + 0x9c*i, i, 25, 210)
	if bed:
		heater(pair, BED, tools, 25, 60, mode=0)


def service(pair):
	pair.call("manage_heaters", limit=600000)
	return pair.original


def modes(pair, rng):
	setup(pair)
	for mode, delta, target, age in product((0, 1, 2, 3, 4, 255),
			(-25, -20.001, -20, -1, 0, 0.5, 1, 20, 20.001, 25), (19.99, 20, 49.99, 50, 180),
			(5000, 5001)):
		heater(pair, FIRST, 0, target-delta, target, mode, 1)
		pair.write(FIRST + 0x10, 60001-age)
		pair.write(FIRST + 0x34, rng.randrange(4), 1)
		m = service(pair)
		# Each operand is rounded before the controller computes the error.
		observed = single(single(target) - single(target-delta))
		if mode == 2 and target >= 20 and abs(observed) <= 20 and age == 5000:
			require(m.read(DUTY, 1) == 71, mode, delta, target, age, observed)
		if target < 20:
			require(m.read(DUTY, 1) == 0)
		if target >= 20 and delta == 25:
			require(m.read(DUTY, 1) == 237)
	for i in range(600):
		current = rng.uniform(30, 240)
		target = current + rng.uniform(-20, 20)
		heater(pair, FIRST, 0, current, target, (1, 3)[i % 2], rng.randrange(8))
		pair.write(FIRST + 0x14, f(rng.uniform(-500, 700)))
		pair.write(FIRST + 0x1c, pack("<fff", rng.uniform(-1, 60), rng.uniform(0, 35), rng.uniform(0, 40)))
		pair.write(FIRST + 0x34, i % 4, 1)
		pair.write(FIRST + 0x38, pack("<4f", *(current+rng.uniform(-4, 4) for _ in range(4))))
		pair.write(FIRST + 0x54, 0)
		service(pair)


def transitions(pair):
	def notify(m, code, repeats, *_):
		m.events.append(("reached", code, repeats))

	with pair.intercept("temperature_reached"):
		for tools in (1, 2, 6):
			setup(pair, tools, 1)
			pair.mock("temperature_reached", notify)
			for i in range(tools + 1):
				h = pair.original.read(TABLE + 4*i)
				pair.write(h + 0x48, 1, 1)
			require(not any(e[0] == "reached" for e in service(pair).events))
			for i in range(tools + 1):
				h = pair.original.read(TABLE + 4*i)
				pair.write(h + 8, pair.original.read(h + 12))
			events = [e for e in service(pair).events if e[0] == "reached"]
			require(events == [("reached", 50*(i+1) & 255, 3) for i in range(tools + 1)], events)
			require(not any(e[0] == "reached" for e in service(pair).events))
	for mode, abnormal, offset in product((0, 1, 2, 3), (0x7fc00000, 0xffc00000, 0x7f800000,
			0xff800000), (8, 12, 0x14, 0x1c, 0x20, 0x24)):
		setup(pair)
		heater(pair, FIRST, 0, 100, 105, mode, 1)
		pair.write(FIRST + offset, abnormal)
		m = service(pair)
		if mode == 1 and offset == 8 and abnormal == 0xffc00000:
			require(m.read(DUTY, 1) == 0)


def faults(pair):
	for tools, bed in ((0, 0), (0, 1), (1, 0), (1, 1), (2, 1), (3, 1), (6, 1)):
		for buffered in (False, True):
			setup(pair, tools, bed, buffered)
			service(pair)
			for index in range(tools + bed):
				for reading in (-10.001, -10., 110., 110.001, 260., 260.001):
					setup(pair, tools, bed, buffered)
					h = pair.original.read(TABLE + 4*index)
					pair.write(h + 8, f(reading))
					pair.write(ERRORS, 10, 1)
					pair.write(h + 0x48, 0x10, 1)
					m = service(pair)
					failed = reading < -10 or reading > (110 if index == tools else 260)
					require(bool(m.read(MOTION, 1) & 4) == failed)
					require(bool(m.read(NOTICE, 1)) == failed)
					if failed:
						require(m.read(DEBUG, 1) & 8 and m.read(h + 0x48, 1) & 8)
						require(b"Disabling all heaters" in reports.output(m))
						for i in range(tools + bed):
							require(m.read(m.read(TABLE+4*i) + 12) == 0 and m.read(DUTY+i, 1) == 0)
						service(pair)
	for count, tune, debug in product((0, 9, 10, 255), (0, 1, 255), (0, 8)):
		setup(pair, 1, 1)
		pair.write(TUNE, tune, 1)
		pair.write(ERRORS, count, 1)
		pair.write(DEBUG, debug, 1)
		pair.write(FIRST + 8, f(-30))
		pair.write(BED + 8, f(150))
		service(pair)
	# Exercise the common counter across channels and across calls.
	setup(pair, 1, 1)
	pair.write(BED + 8, f(111))
	for i in range(10):
		m = service(pair)
		require(m.read(ERRORS, 1) == i+1 and not m.read(MOTION, 1))
	pair.write(BED + 8, f(50))
	require(service(pair).read(ERRORS, 1) == 9)
	pair.write(FIRST + 8, f(-20))
	pair.write(BED + 8, f(111))
	require(service(pair).read(MOTION, 1) & 4)


def changed_count(pair):
	# These two copies of the report in stock take the extruder label path
	# only if the count changes between consecutive reads. Start counting
	# after the debug setter so its own unrolled reads cannot shift the test.
	reads = {}

	def setter(m, level, *_):
		m.write(DEBUG, level, 1)
		reads.setdefault(m, 0)
		m.events.append(("debug", level))

	def read_count(cpu, access, addr, size, value, m):
		if m in reads:
			reads[m] += 1
			if reads[m] in (2, 3):
				m.write(addr, int(reads[m] == 3), 1)

	with pair.intercept("set_debug_level"):
		for over_bed, buffered in product((False, True), repeat=2):
			reads.clear()
			setup(pair, 1, 1, buffered)
			pair.mock("set_debug_level", setter)
			pair.write(ERRORS, 10, 1)
			pair.write((BED if over_bed else FIRST) + 8, f(150 if over_bed else 300))
			count = CONFIG + 0x74
			hooks = [m.cpu.hook_add(unicorn.UC_HOOK_MEM_READ, read_count, m, count, count) for m in pair.machines]
			try:
				# Discard blocks translated before the read hook was present.
				for m in pair.machines:
					m.cpu.ctl_flush_tb()
				m = service(pair)
				require(b"extruder 0" in reports.output(m))
			finally:
				for m, hook in zip(pair.machines, hooks):
					m.cpu.hook_del(hook)
					m.cpu.ctl_flush_tb()


def coupling(pair):
	for flags, age, errors, enabled in product((0, 2, 4, 6), (0, 59999, 60000, 60001, 0xffffffff),
			(0, 9, 10, 255), (0, 64)):
		setup(pair, 1, 1)
		pair.write(MOTION + 1, enabled, 1)
		pair.write(ERRORS, errors, 1)
		pair.write(FIRST + 0x48, flags, 1)
		pair.write(FIRST + 0x4c, (60001-age) & 0xffffffff)
		pair.write(FIRST + 0x50, f(24.125))
		service(pair)
	for index, flags, change, buffered in product((0, 1), (2, 4), (0.999, 1., 50., 50.001, -50.001), (0, 1)):
		setup(pair, 1, 1, buffered)
		h = (FIRST, BED)[index]
		pair.write(h + 8, f(55))
		pair.write(h + 12, f(55-change))
		pair.write(h + 0x48, flags, 1)
		pair.write(h + 0x50, f(55-change))
		pair.write(ERRORS, 10, 1)
		m = service(pair)
		tripped = change < 1 if flags == 2 else abs(change) > 50
		require(bool(m.read(h+0x48, 1) & 16) == tripped)
		if tripped:
			require(m.read(DUTY, 1) == m.read(DUTY + 1, 1) == 0)
			require(b"decoupled" in reports.output(m))
	# Extra channel with a disabled bed exercises the missing-bed return path.
	setup(pair, 1, 1)
	pair.write(CONFIG + 0x75, 0, 1)
	pair.write(CONFIG + 0x68, f(-20))
	service(pair)


def sampled(pair):
	setup(pair, 1, 1)
	pair.write(DERIVED + 0x14, 2, 1)
	pair.write(DERIVED + 0x31, 3, 1)
	pair.write(FIRST + 1, 1, 1)
	pair.write(BED + 1, 1, 1)
	pair.write(0x2000ce30, pack("<4H", 3900, 1, 3800, 2))
	# Run the real C filter, temperature conversion and control in sequence.
	for _ in range(64):
		pair.call("pwm_and_adc")
	m = service(pair)
	require(m.read(DUTY, 1) == m.read(DUTY+1, 1) == 237)
	require(26 < unpack("<f", m.cpu.mem_read(FIRST+8, 4))[0] < 27)
	require(36 < unpack("<f", m.cpu.mem_read(BED+8, 4))[0] < 37)
	pair.write(0x2000ce30, bytes(8))
	for _ in range(64):
		pair.call("pwm_and_adc")
	for _ in range(11):
		m = service(pair)
	require(m.read(MOTION, 1) & 4 and m.read(DUTY, 2) == 0)
	clears = set()
	for _ in range(512):
		pair.call("pwm_and_adc")
		for _, address, _, value in m.events:
			require(address not in (0x40011010, 0x40010810))
			clears.add((address, value))
	require({(0x40011014, 8), (0x40010814, 1)} <= clears)


def verify(pair):
	with pair.intercept("buffer_write"):
		for code, repeats in product((0, 50, 100, 255), (0, 3, 255)):
			pair.call("temperature_reached", code, repeats)
		modes(pair, Random(0x2ed10))
		transitions(pair)
		faults(pair)
		changed_count(pair)
		coupling(pair)
		sampled(pair)
