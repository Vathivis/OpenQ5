"""Check extruder outputs, pin routing, suspension, initialization and PID bounds."""
from itertools import product
from random import Random
from struct import pack

from machine import require
import thermal_adc_test as adc
from thermal_control_test import BED, CONFIG, DERIVED, TABLE, TICK, TOOLS

ACTIVE = TABLE + 0x24
TARGETS = (0, 0x80000000, 1, 0x80000001, 0x43480000, 0xc3480000,
	0x7f800000, 0xff800000, 0x7fc00000, 0xff800001)
GAINS = (0, 0x80000000, 0x7f800001, 0xff800123, 0x7f800000, 0x05000000, 0x41000000)


def tool(i):
	return TOOLS + 0x9c*i


def outputs(pair, mock):
	def write(name):
		def record(m, pin, value, *_):
			m.events.append((name, pin, value))
		return record

	pair.reset()
	if mock:
		pair.mock("pin_write", write("pin"))
		pair.mock("write_output", write("output"))
	# Descriptor 89 has no mapped output port in stock. Compare the
	# controller's arguments at the GPIO boundary for that pin only.
	pins = (29, 0, 88, 90, 127, 128, 255) + ((89,) if mock else ())
	for count, number, invert, pin in product((0, 1, 2, 6, 255), (0, 1, 2, 255),
			(0, 1, 2, 255), pins):
		pair.write(CONFIG + 0x74, count, 1)
		pair.write(CONFIG + 0x79, bytes([invert, invert ^ 1]))
		pair.write(CONFIG + 0xfc, invert, 1)
		active = tool(1)
		pair.write(ACTIVE, active)
		pair.write(active, number, 1)
		pair.write(active + 0x14, bytes([pin, invert ^ 1]))
		for name, level in (("set_extruder_step", 1), ("clear_extruder_step", 0)):
			pair.call(name)
			events = pair.original.events
			if count == 1 or (count in (2, 6) and number == 0):
				expected = ("pin", 17, level) if mock else ("write", 0x40011410 + 4*(1-level), 4, 64)
				require(events == [expected])
			elif mock and count in (2, 6) and number == 1:
				require(events == [("pin", 0xffffffff, level)])
			else:
				require(not events)
		for direction in (0, 1, 255):
			pair.call("extruder_direction", direction)
		pair.call("enable_extruder")
		if mock:
			expected = []
			if count == 1:
				expected = [("pin", 29, invert)]
			elif count in (2, 6) and pin < 128:
				expected = [("output", pin, invert ^ 1)]
			require(pair.original.events == expected)


def unmapped_pin(pair):
	# Stop at the pin API. Descriptor 89 has a zero port and no mask.
	# Do not create a mapping for the original invalid peripheral access.
	with pair.intercept("pin_mode", "pin_write", "write_output"):
		for level in (0, 1, 2):
			pair.reset()
			pair.write(CONFIG+0x74, 2, 1)
			pair.write(TOOLS+0x14, bytes([89, level]))
			pair.write(tool(1)+0x14, 255, 1)
			pair.mock("pin_mode", lambda m, pin, mode, *_: m.events.append(("mode", pin, mode)))
			pair.mock("pin_write", lambda m, pin, value, *_: m.events.append(("pin", pin, value)))
			pair.mock("write_output", lambda m, pin, value, *_: m.events.append(("output", pin, value)))
			adc.setup(pair, 0, 0)
			pair.call("init_extruders")
			require(("mode", 89, 1) in pair.original.events)
			require(("pin", 89, int(not level)) in pair.original.events)
			pair.call("enable_extruder")
			require(pair.original.events == [("output", 89, level)])
			for name in ("disable_extruders", "suspend_extruders"):
				pair.call(name)
				require(pair.original.events == [("pin", 89, int(not level))])


def suspend(pair):
	pair.reset()
	for tools, seed in product((0, 1, 2, 3, 6, 255), range(len(TARGETS))):
		pair.write(CONFIG + 0x74, tools, 1)
		for i in range(6):
			pin = (29, 128, 1, 88, 90, 255)[(i + seed) % 6]
			pair.write(tool(i) + 0x14, bytes([pin, (i+seed) % 3]))
			pair.write(tool(i) + 0x3c, TARGETS[(i + seed) % len(TARGETS)])
		pair.call("disable_extruders")
		disabled = list(pair.original.events)
		pair.call("suspend_extruders")
		require(pair.original.events == disabled)
		active = tools if tools <= 6 else 0
		for i in range(6):
			bits = TARGETS[(i+seed) % len(TARGETS)]
			if i < active and 0 < bits <= 0x7f800000:
				bits |= 1 << 31
			require(pair.original.read(tool(i)+0x3c) == bits)
		# A second suspend preserves both negative targets and signed zeros.
		pair.call("suspend_extruders")


def init(pair):
	rng = Random(0x2f858)
	for tools, bed, mode, gain in product((0, 1, 2, 6, 255), (0, 1, 2), (0, 1), GAINS):
		pair.reset()
		pair.write(TOOLS, rng.randbytes(0x440))
		pair.write(CONFIG + 0x74, bytes([tools, bed]))
		pair.write(TICK, 0xfffffff0)
		pair.write(BED+3, mode, 1)
		pair.write(BED+0x18, bytes([160, 30]))
		pair.write(BED+0x20, gain)
		pair.write(DERIVED+0x14, rng.randrange(5), 1)
		pair.write(0x2000cdcc, bytes([1, 2, 0, 3]))
		sensors = []
		for i in range(6):
			pair.write(tool(i)+0x14, bytes([rng.choice((29, 0, 88, 90, 128, 255)), rng.randrange(3)]))
			sensor = rng.choice((1, 100, 101, 102, 103))
			sensors.append(sensor)
			pair.write(tool(i)+0x31, sensor, 1)
		adc.setup(pair, rng.randrange(3), rng.randrange(3))
		pair.call("init_extruders")
		m = pair.original
		adc.check_start(pair)
		require(m.read(ACTIVE) == TOOLS)
		active = tools if tools <= 6 else 0
		for i in range(active):
			require(m.read(tool(i)+0x40) == 0xfffffff0)
		for addr in (0x42230194, 0x42230198):
			count = sum(s in (101, 102) for s in sensors[:active])
			require(m.events.count(("write", addr, 4, 1)) == count)
		if bed == 1 and mode == 1 and gain == 0x05000000:
			require(m.read(BED + 0x2c) == 0x7f800000)
		pair.call("heater_integral_limits", BED)
		if mode == 1 and gain == 0x7f800001:
			require(m.read(BED + 0x2c) == m.read(BED + 0x30) == gain)


def startup(pair):
	for tools, bed, kind in product((1, 2), (0, 1), (1, 101, 102)):
		pair.reset()
		pair.write(CONFIG+0x74, bytes([tools, bed]))
		pair.write(CONFIG+5, bytes([kind, 1, 1]))
		pair.write(CONFIG+0xfc, bytes([1, 0]))
		pair.write(TICK, 2000)
		pair.call("assign_adc_channels")
		pair.call("init_heater_channels")
		adc.setup(pair, 1, 1)
		pair.call("init_extruders")
		pair.call("enable_extruder")
		pair.call("extruder_direction", 1)
		pair.call("set_extruder_step")
		pair.call("clear_extruder_step")
		pair.write(TOOLS + 0x3c, pack("<f", 205))
		pair.call("suspend_extruders")
		require(pair.original.read(TOOLS + 0x3c) == 0xc34d0000)


def verify(pair):
	outputs(pair, False)
	with pair.intercept("pin_write", "write_output"):
		outputs(pair, True)
	unmapped_pin(pair)
	suspend(pair)
	init(pair)
	startup(pair)
