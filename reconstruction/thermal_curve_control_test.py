"""Exercise each populated curve through ADC setup, DMA, TIM4 and control."""
from struct import pack, unpack

from machine import require
import reports
import thermal_adc_test as adc
import thermal_control_test as h
import thermal_linked_motion_test as link
import thermal_periodic_test as periodic
import thermal_pwm_test as pwm
from thermal_sensor_test import CURVES
from thermal_targets_test import bits

TIM4 = 0x40000800


def configure(pair, types, tools, bed):
	periodic.setup(pair, tools, bed)
	pair.write(h.CONFIG+5, bytes(types))
	for i in range(tools):
		pair.write(h.CONFIG+0x100+20*i, pack("<3fB", 14.2, 0.5, 5, 237+i))
		pair.write(h.CONFIG+0x10d+i, 1, 1)
	pair.write(periodic.REPORTS, 5, 1)
	pair.call("assign_adc_channels")
	pair.call("init_heater_channels")
	adc.setup(pair, 0, 0)
	pair.call("init_extruders")
	adc.check_start(pair)
	link.timer.timer_state(pair, 1)
	pair.call("init_tim4")
	for i in range(tools):
		pair.call("set_hotend_target", bits(195), i, 1, 0)
	if bed:
		pair.call("set_bed_target", bits(60), 1)
	pair.write(h.ERRORS, 10, 1)
	pair.write(pwm.TICKS, 326)


def analog(pair, tools, bed, types, base):
	configure(pair, types, tools, bed)
	m = pair.original
	enabled = [i for i in range(3) if (i < tools or (i == 2 and bed)) and types[i] != 101]
	require(m.read(h.DERIVED+0x14, 1) == len(enabled))
	sums = [0, 0, 0]
	for k in range(64):
		# Distinct signals in the three physical slots and a changing
		# fourth DMA word. Low bits are discarded before accumulation.
		words = [(value+(k*(2*i+1) % 17)) & 4095 for i, value in enumerate(base)]
		for i, word in enumerate(words):
			sums[i] += word >> 2
		pair.write(pwm.SAMPLES, pack("<4H", *words, k*61))
		pair.write(TIM4+16, 1, 2)
		pair.call("tim4_irq")
		require(m.read(pwm.COUNT) == (k+1)%64)
		require(m.read(periodic.DUE, 1) == (k == 63))
		if k != 63:
			require([m.read(pwm.SUM+4*j) for j in range(len(enabled))] == [sums[i] for i in enabled])
	require(not m.read(pwm.SUM, 12))
	filtered = [sums[i] >> 4 for i in enabled]
	require([m.read(pwm.FILTERED+2*j, 2) for j in range(len(enabled))] == filtered)
	pair.call("periodic_service", limit=3000000)
	require(not m.read(periodic.DUE, 1) and m.read(periodic.REPORTS, 1) == 4)
	bad = False
	for i in range(tools+bed):
		physical = i if i < tools else 2
		heater = m.read(h.TABLE+4*i)
		kind = types[physical]
		require(m.read(heater+1, 1) == kind)
		raw = m.read(heater+4, 2)
		temp = unpack("<f", m.cpu.mem_read(heater+8, 4))[0]
		if kind == 101:
			require(raw == 4095 and temp == 0)
		else:
			channel = enabled.index(physical)
			require(m.read(heater+2, 1) == channel)
			counts = filtered[channel]
			require(raw == (counts if kind == 13 else 4092-counts), kind, raw, counts)
		bad |= temp < -10 or temp > (110 if i == tools else 260)
	require(bool(m.read(h.DEBUG, 1) & 8) == bad)
	require(bool(m.read(h.MOTION, 1) & 4) == bad)
	require((b"Disabling all heaters" in reports.output(m)) == bad)
	require(m.read(h.ERRORS, 1) == (10 if bad else 9))
	if bad:
		for i in range(tools+bed):
			require(not m.read(m.read(h.TABLE+4*i)+12) and not m.read(h.DUTY+i, 1))
	return bad


def verify(pair):
	with pair.intercept(*link.SERVICES):
		hits = set()
		for i, kind in enumerate(CURVES):
			other = CURVES[(i+1) % len(CURVES)]
			for tools, bed, types in (
					(1, 1, (kind, 101, other)),
					(2, 1, (other, kind, kind)),
					(2, 1, (101, kind, other)),
					(2, 1, (kind, 101, other)),
					(2, 0, (101, kind, 101)),
					(1, 1, (101, 101, kind))):
				for base in ((3904, 1793, 3424), (0, 4079, 15), (4079, 42, 4079)):
					hits.add(analog(pair, tools, bed, types, base))
		require(hits == {False, True})
