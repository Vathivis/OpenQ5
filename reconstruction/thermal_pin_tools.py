"""Verify the stored enable-pin path separately from fixed tool pins."""
from itertools import product

import unicorn as uc

from machine import require
import thermal_adc_test as adc
from thermal_extruders_test import ACTIVE, CONFIG, tool
from thermal_pin_commands import CLEAR, SET, completed_call
from thermal_pin_gaps import CLOCK
from thermal_sensor_gaps import observe_unmapped

PIN_SET = (0xf3da, uc.UC_MEM_WRITE_UNMAPPED, 16, 4, 0)
PIN_CLEAR = (0xf3de, uc.UC_MEM_WRITE_UNMAPPED, 20, 4, 0)
ENABLES = (0, 1, 2, 0xff)
SEED = 0x20202020


def records(pair):
	# Deliberately prefill both enable pins with the invalid index,
	# then let the actual channel initializer choose both descriptors.
	for count, level, bed in product((1, 2), ENABLES, (0, 1)):
		pair.reset()
		pair.write(CONFIG+0x74, bytes([count, bed]))
		pair.write(CONFIG+0xfc, bytes([level, level ^ 1]))
		for i in range(2):
			pair.write(tool(i)+0x14, 89, 1)
		pair.call("init_heater_channels")
		require(pair.original.read(tool(0)+0x14, 1) == 29)
		require(pair.original.read(tool(1)+0x14, 1) == (255 if count == 2 else 89))
		adc.setup(pair, 0, 0)
		pair.call("init_extruders")
		for index in range(count):
			pair.write(ACTIVE, tool(index))
			pair.call("enable_extruder")
			if index:
				require(not pair.original.events)
			else:
				require(pair.original.events == [("write", 0x40010c10 if level == 1 else 0x40010c14, 4, 8)])
			pair.call("disable_extruders")
			pair.call("suspend_extruders")


def prepare(pair, count, selected, pin, level):
	pair.reset()
	pair.write(CLOCK, SEED)
	pair.write(CONFIG+0x74, count, 1)
	pair.write(CONFIG+0xfc, level, 1)
	pair.write(ACTIVE, tool(selected))
	for i in range(2):
		pair.write(tool(i), i, 1)
		pair.write(tool(i)+0x14, bytes([pin if i == selected else 255, level]))
		pair.write(tool(i)+0x3c, 0x43480000)


def controls(pair):
	# Positive neighboring values and sign extension of the stored byte.
	for index, pin, level in product((0, 1), (0, 29, 88, 90, 127, 128, 255), ENABLES):
		prepare(pair, 2, index, pin, level)
		for name in ("enable_extruder", "disable_extruders", "suspend_extruders"):
			pair.call(name)
			require(len(pair.original.events) == int(pin <= 88))
		adc.setup(pair, 0, 0)
		pair.call("init_extruders")
	# The single-tool enable uses a fixed pin even if the record is changed.
	for level in ENABLES:
		prepare(pair, 1, 0, 89, level)
		pair.call("enable_extruder")
		require(pair.original.events == [("write", 0x40010c10 if level == 1 else 0x40010c14, 4, 8)])


def injected(pair, accesses):
	count = 0
	for tools, index in ((1, 0), (2, 0), (2, 1)):
		for name, level in product(("init_extruders", "disable_extruders", "suspend_extruders", "enable_extruder"),
				ENABLES):
			if name == "enable_extruder" and tools == 1:
				continue
			prepare(pair, tools, index, 89, level)
			request = PIN_CLEAR if level else PIN_SET
			if name == "init_extruders":
				adc.setup(pair, 0, 0)
			elif name == "enable_extruder":
				request = SET if level == 1 else CLEAR
			completed_call(pair, accesses, "q5_"+name, (), [request], masked=level & 1)
			want = list(pair.rewrite.events)
			if name == "init_extruders":
				# The two normal direction and step calls precede the
				# injected descriptor. Seed the clock bits to isolate the
				# extra read/write from all later real ADC and DMA effects.
				require(len(want) == 74)
				want[8:8] = [("read", CLOCK, 4, SEED), ("write", CLOCK, 4, SEED)]
				adc.check_start(pair)
				require(not any(any(m.inputs.values()) for m in pair.machines))
			else:
				require(not want)
			require(pair.original.events == want)
			if name == "suspend_extruders":
				for i in range(tools):
					require(pair.rewrite.read(tool(i)+0x3c) == 0xc3480000)
			count += 1
	return count


def verify(pair):
	records(pair)
	controls(pair)
	with observe_unmapped(pair.original.cpu) as accesses:
		count = injected(pair, accesses)
	require(count == 44)
	pair.reset()
	return count
