"""Follow the configured SPI2 tool sensors while the display and ADC are active."""
from collections import deque
from pathlib import Path
from struct import pack

from unicorn import UC_HOOK_MEM_WRITE

import display_targets_board as d
from machine import require
from thermal_board_display_interrupt import FaultRecord
from thermal_board_eeprom import ThermalDevices
from thermal_board_preset import PanelTrial
from thermal_board_profile import profile
from thermal_board_sensor_settings import SENSORS, check_profile
from thermal_board_test import ROOM, bits, h, pwm
from thermal_digital_fault_test import STATUS, DATA, SELECT, FAULT, GOOD

REFERENCE = Path(__file__).with_name("thermal_board_digital.tsv")
TOOLS = (h.FIRST, h.FIRST+0x9c)


def retained(image, tools, bed=1):
	saved = bytearray(image)
	saved[0x698] = len(tools)
	codes = (tools[0], tools[1] if len(tools) == 2 else 1, bed)
	for (_, _, cell), value in zip(SENSORS, codes, strict=True):
		saved[cell] = value
	return bytes(saved)


def sensor_bus(unit):
	unit.frames = deque()
	unit.selects = []
	m = unit.m

	def select(cpu, access, addr, size, value, data):
		require(size == 4 and addr in SELECT and value in (0, 1))
		require(not m.inputs.get(STATUS) and not m.inputs.get(DATA))
		unit.selects.append((addr, value))
		if value == 0:
			# The actual SPI2 driver clocks all four bytes while selected.
			frame = unit.frames.popleft()
			m.feed(STATUS, [2, 1]*4)
			m.feed(DATA, frame.to_bytes(4, "big"))
		else:
			m.inputs.pop(STATUS)
			m.inputs.pop(DATA)

	def second_tool(cpu, pc, width, user):
		# Supply a different ADC value on each of the three DMA inputs.
		cpu.mem_write(pwm.SAMPLES+2, pack("<H", 680))

	unit.u.hook_add(UC_HOOK_MEM_WRITE, select, None, SELECT[0], SELECT[1])
	unit.at(unit.entries["q5_tim4_irq"], second_tool)
	unit.u.ctl_flush_tb()


def cycle(t, tools, frame, errors):
	m = t.m
	indices = [i for i, code in enumerate(tools) if code == 102]
	frames = [frame | j << 18 for j in range(len(indices))]
	selects = [(SELECT[i], level) for i in indices for level in (0, 1)]
	for unit in t.boards:
		unit.selects.clear()
		unit.frames.extend(frames)
	require(not t.service((1000, ROOM)))
	for unit in t.boards:
		require(unit.selects == selects and not unit.frames)
		require(any(event[0] == "touch" for event in unit.m.events))
		require(unit.bus.touch is None and not unit.bus.axis and not unit.bus.selected)
	require(m.read(h.ERRORS, 1) == errors and not m.read(h.DUTY, len(tools)+1))
	require(m.read(h.BED+8) == bits(25) and m.read(h.BED+4, 2) == 4092-ROOM)

	temps, counts = [], []
	for i, code in enumerate(tools):
		heater = TOOLS[i]
		if code == 102:
			f = frames[indices.index(i)]
			value = 20000 if f & FAULT else f >> 18
			require(m.read(heater+8) == bits(value/4))
			temps.append(f"{value/4:.2f}")
			# M105 X1 also subtracts the digital reading from 4092.
			counts.append(4092-value)
		else:
			adc = (1000, 680)[i]
			value = 4092-adc
			require(m.read(pwm.FILTERED, 2) == adc)
			temps.append(("153.81", "175.20")[i])
			counts.append(adc)
		require(m.read(heater+4, 2) == value)
	text = f"T:{temps[0]} /0 B:25.00 /0 RAW{len(tools)}:{ROOM} B@:0 @:0"
	for i, temp in enumerate(temps):
		if len(tools) == 2:
			text += f" T{i}:{temp} /0 @{i}:0"
		text += f" RAW{i}:{counts[i]}"
	require(t.send("M105 X1") == text.encode()+b"\r\n")


def exercise(t, tools):
	m = t.m
	analog = tools.count(1)
	require(m.read(h.DERIVED+0x14, 1) == analog+1)
	require(m.read(h.BED+1, 2) == 1+256*analog)
	# If tool 0 is digital, the analog tool 1 uses the first filtered
	# result. The sequence builder copies the first descriptor anyway.
	require(m.read(0x2000cdcc, analog+1) == (1 if tools[0] == 1 else 0))
	for i, code in enumerate(tools):
		channel = i+1 if code == 102 else 0
		require(m.read(TOOLS[i]+1, 2) == code+256*channel)
	for unit in t.boards:
		sensor_bus(unit)
	n = tools.count(102)
	for frame, errors in ((GOOD, 0), (700 << 18, 0), (GOOD | FAULT, n), (GOOD, n-1)):
		cycle(t, tools, frame, errors)


def verify(sections, entries, raw=None, offsets=None, update=False):
	record = FaultRecord(sections, entries, raw, offsets)
	image = profile(record)
	for tools in ((102,), (102, 102), (1, 102), (102, 1)):
		saved = retained(image, tools)
		with d.interactive(*record.arguments, d.PRESET, d.FORMATS, 0xee, image=saved) as boards:
			for unit in boards:
				ThermalDevices.watch(unit)
			t = PanelTrial(boards, record.rows, f"0\tdigital {tools}")
			t.commands = 1  # M115 on entry
			record.trials.append(t)
			exercise(t, tools)
			require(not t.unit.writes and t.unit.eeprom == saved)
		for unit in boards:
			unit.m.events.clear()
	return record.finish(REFERENCE, update)


def self_test(sections, entries):
	return verify(sections, entries)
