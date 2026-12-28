"""Check the first unavailable ADC conversion without following null pointers."""
from collections import Counter
from copy import copy
from struct import pack

from unicorn import UC_HOOK_CODE
from unicorn import arm_const as arm

from machine import FLASH, REGS, require
from terminal import compare_stop
from receiver import PENDING, SLOT
import reports
import thermal_control_test as h
import thermal_periodic_test as periodic
import thermal_pwm_test as pwm
import thermal_startup_channels_test as boot
import thermal_startup_motion_test as motion
from thermal_linked_waits_test import WATCHDOG
from thermal_sensor_test import ABSENT
from thermal_targets_test import bits

HEATERS = (h.FIRST, h.FIRST+0x9c, h.BED)
INPUTS = (3912, 744, 3428)


def before_missing(pair, channel, kind, entry, *args):
	def monitor(m, start, handles):
		u = m.cpu
		original = m is pair.original
		visited = []
		require(all(begin >= FLASH+0x8000 for begin, end, flags in u.mem_regions()))
		if original:
			read = FLASH+0x30154
			stops = [FLASH+(0x30396 if kind < 50 else 0x30428)]
		else:
			read = pair.entries["q5_read_temperature"]
			end = min(addr for addr in pair.entries.values() if addr > read)
			# Locate the compiled Thumb UDF. Inspect code only on this
			# machine and never supply an address-zero memory alias.
			stops = [pc for pc in range(read, end, 2) if u.mem_read(pc+1, 1)[0] == 0xde]
			require(stops)

		def reached(cpu, pc, size, data):
			heater = cpu.reg_read(REGS[0])
			m.events.append(("sensor", heater, m.read(heater+1, 1)))

		def stop(cpu, pc, size, data):
			if original:
				# Earlier channels can use the same load with a valid
				# application table. They must finish before this stop.
				if cpu.reg_read(REGS[6]) != HEATERS[channel]:
					require(cpu.reg_read(REGS[2]) >= FLASH+0x8000)
					return
				require(size == 4 and cpu.reg_read(REGS[2]) == 0)
				require(cpu.reg_read(REGS[4]) == kind-(1 if kind < 50 else 46))
			else:
				require(u.mem_read(pc+1, 1)[0] == 0xde)
			visited.append(pc)
			cpu.emu_stop()

		def check():
			require(visited == [u.reg_read(arm.UC_ARM_REG_PC)])
			require(visited[0] in stops)

		handles.append(u.hook_add(UC_HOOK_CODE, reached, None, read, read))
		for pc in stops:
			handles.append(u.hook_add(UC_HOOK_CODE, stop, None, pc, pc))
		return check

	# Keep these nonreturning boundary comparisons separate from the
	# successful call counts in the shared tracker.
	boundary = copy(pair)
	boundary.counts = Counter()
	compare_stop(boundary, entry, args, monitor, limit=2000000)
	require(boundary.counts.total() == 1)
	m = pair.original
	require(m.events.count(WATCHDOG) == 1)
	require(m.events[-1] == ("sensor", HEATERS[channel], kind))
	require(not m.read(HEATERS[channel]+8))
	return [event[1] for event in m.events if event[0] == "sensor"]


def fixture(pair, channel, kind):
	types = [1, 1, 1]
	types[channel] = kind
	seq = motion.Sequence(pair, bytes(2048), (3, 2, 1, tuple(types), 0))
	m = seq.m
	require(m.read(h.DERIVED+0x14, 1) == 3)
	for i, heater in enumerate(HEATERS):
		require(m.read(h.TABLE+4*i) == heater)
		require(m.read(heater+1, 2) == types[i]+256*i)
		require(not m.read(heater+4, 8))
	pair.write(pwm.SAMPLES, pack("<4H", *INPUTS, 27))
	return seq


def until(seq, pulses, inputs=INPUTS):
	m, pair = seq.m, seq.pair
	while seq.clock.count[motion.TIM4] < pulses:
		base = seq.clock.first()
		if base != motion.SYSTICK:
			pair.write(base+16, 1, 2)
		pair.call(motion.IRQS[base])
		for device, clock in seq.clocks.items():
			clock.advance(device, base)
	seq.sync()
	require(m.read(h.TICK) == pulses*21109//72000)
	require(m.read(periodic.DUE, 1) == int(pulses >= 390))
	for i, raw in enumerate(inputs):
		require(m.read(pwm.FILTERED+2*i, 2) == (raw if pulses >= 64 else 0))
	for heater in HEATERS:
		require(not m.read(heater+4, 8))


def expected_raw(kind, sample):
	return 4092-sample if kind < 50 else sample


def requests(seq):
	require(seq.dispatch(b"M104 S200") == b"TargetExtr0:200\r\n")
	require(seq.dispatch(b"M140 S65") == b"TargetBed:65\r\n")
	require(seq.m.read(h.DUTY) == 0xff000000)


def periodic_read(pair, channel, kind, delayed=False):
	seq = fixture(pair, channel, kind)
	m = seq.m
	requests(seq)
	for n in (63, 64, 389):
		until(seq, n)
		pair.call("idle_service")
		require(not m.read(h.ERRORS, 1) and not m.read(h.DUTY, 3))
		require(not any(m.read(heater+4, 8) for heater in HEATERS))
	until(seq, 390)
	require(m.read(h.TICK) == 114 and m.read(periodic.DUE, 1))
	require(seq.dispatch(b"M105").startswith(b"T:0.00 /200 B:0.00 /65 B@:0 @:0 "))
	require(m.read(periodic.DUE, 1))
	inputs = INPUTS
	if delayed:
		# Two timer requests collapse into one due flag. At service
		# entry the second group of filtered samples is already live.
		inputs = (744, 3912, 3760)
		pair.write(pwm.SAMPLES, pack("<4H", *inputs, 27))
		until(seq, 780, inputs)
		require(m.read(h.TICK) == 228)
	order = before_missing(pair, channel, kind, "idle_service")
	require(order == list(HEATERS[:channel+1]) and not reports.output(m))
	require(not m.read(periodic.DUE, 1) and m.read(periodic.REPORTS, 1) == 5)
	require(m.read(h.FIRST+12) == bits(200) and m.read(h.BED+12) == bits(65))
	require(m.read(h.DUTY) == 0xff000000+(255 if channel else 0))
	require(not m.read(pwm.LATCH, 3) and not m.read(h.ERRORS, 1))
	for i, heater in enumerate(HEATERS):
		if i < channel:
			require(m.read(heater+4, 2) == 4092-inputs[i])
			require(m.read(heater+8) == bits(25 if inputs[i] == 3912 else 170))
		elif i == channel:
			require(m.read(heater+4, 2) == expected_raw(kind, inputs[i]))
		else:
			require(not m.read(heater+4, 8))


def tuning_read(pair, channel, kind, n):
	seq = fixture(pair, channel, kind)
	m = seq.m
	requests(seq)
	until(seq, n)
	seq.receive(f"M303 S200 P{channel} R5 X1".encode())
	order = before_missing(pair, channel, kind, "dispatch_command", SLOT)
	require(order == [HEATERS[channel]] and m.read(PENDING, 1))
	require(reports.output(m) == b"Info:PID Autotune start\r\n")
	require(m.read(h.TICK) == n*21109//72000 and m.read(pwm.TICKS) == n)
	require(not m.read(periodic.DUE, 1) and m.read(h.TUNE, 1) == channel)
	require(m.read(h.DUTY) == 0xff000000 | 255 << (8*channel))
	require(not m.read(pwm.LATCH, 3) and not m.read(h.ERRORS, 1))
	require(not any(e[0] == "store" for e in m.events))
	for i, heater in enumerate(HEATERS):
		require(not m.read(heater+12))
		if i == channel:
			require(m.read(heater+4, 2) == expected_raw(kind, INPUTS[i] if n >= 64 else 0))
		else:
			require(not m.read(heater+4, 8))


def verify(pair):
	with pair.intercept(*boot.SERVICES):
		for index, kind in enumerate(ABSENT):
			for channel in range(3):
				periodic_read(pair, channel, kind)
				tuning_read(pair, channel, kind, (0, 63, 64)[(index+channel)%3])
		for channel, kind in enumerate((5, 50, 52)):
			periodic_read(pair, channel, kind, delayed=True)
	pair.reset()
