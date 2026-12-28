"""Check SPI2 sensor timing and the difference between frame faults and timeouts."""
from itertools import product

from machine import require
import reports
import thermal_control_test as h
import thermal_periodic_test as periodic
import thermal_pwm_test as pwm
import thermal_startup_channels_test as boot
import thermal_startup_motion_test as motion
from thermal_linked_waits_test import WATCHDOG
from thermal_sensor_test import SPI
from thermal_targets_test import bits

HEATERS = (h.FIRST, h.FIRST+0x9c, h.BED)
SELECT = (0x42230194, 0x42230198)
STATUS = SPI+8
DATA = SPI+12
FAULT = 1 << 16
GOOD = 680 << 18


def fixture(pair):
	seq = motion.Sequence(pair, bytes(2048), (3, 2, 1, (102, 102, 102), 0))
	m = seq.m
	require(not m.read(h.DERIVED+0x14, 1) and m.read(h.MOTION+1, 1) & 64)
	# The configured bed has digital channel zero. It never asserts
	# a chip select. The two tools use channels one and two.
	for channel, heater in zip((1, 2, 0), HEATERS):
		require(m.read(heater+1, 2) == 102+channel*256)
	require(seq.dispatch(b"M104 S200") == b"TargetExtr0:200\r\n")
	require(seq.dispatch(b"M104 S185 T1") == b"TargetExtr1:185\r\n")
	require(seq.dispatch(b"M140 S65") == b"TargetBed:65\r\n")
	return seq


def inputs(pair, frames, missing=(), receive=False, stalls=0, touch=False):
	# A failing byte returns zero. The remaining bytes are still clocked.
	status, data, expected, raw = [], [], [WATCHDOG], []
	for index, (select, frame) in enumerate(zip(SELECT, frames)):
		expected.append(("write", select, 4, 0))
		value = 0
		for i, byte in enumerate(frame.to_bytes(4, "big")):
			value <<= 8
			failed = 4*index+i in missing
			for flag in (2, 1):
				timeout = failed and flag == (1 if receive else 2)
				n = 501 if timeout else stalls
				status.extend([0]*n)
				expected.extend([("read", STATUS, 2, 0)]*n)
				if timeout:
					break
				status.append(flag)
				expected.append(("read", STATUS, 2, flag))
				if flag == 2:
					expected.append(("write", DATA, 2, 255))
				else:
					data.append(byte)
					expected.append(("read", DATA, 2, byte))
					value |= byte
		expected.append(("write", select, 4, 1))
		signed = value-(1<<32) if value & (1<<31) else value
		raw.append(20000 if value & FAULT else signed >> 18)
	if touch:
		# Two real touch polls after the last sensor transaction.
		status.extend([3]*96)
		data.extend([0]*48)
	pair.feed(STATUS, status)
	pair.feed(DATA, data)
	return expected, (*raw, 0)


def readings(m, expected, values):
	# A fault report on USART3 can occur between the two selections.
	bus = [e for e in m.events if e == WATCHDOG or e[1] in (STATUS, DATA, *SELECT)]
	require(bus[:len(expected)] == expected)
	for heater, value in zip(HEATERS, values):
		require(m.read(heater+4, 2) == value & 65535)
		require(m.read(heater+8) == bits(value/4))


def service(seq, frames):
	pair, m = seq.pair, seq.m
	while not m.read(periodic.DUE, 1):
		base = seq.clock.first()
		if base != motion.SYSTICK:
			pair.write(base+16, 1, 2)
		pair.call(motion.IRQS[base])
		for device, clock in seq.clocks.items():
			clock.advance(device, base)
	require(vars(seq.clock) == vars(seq.clocks[pair.rewrite]))
	require(m.read(h.TICK) == seq.clock.now//72000)
	require(not m.read(pwm.COUNT) and not m.read(pwm.TICKS))
	expected, values = inputs(pair, frames, touch=True)
	pair.call("idle_service", limit=4000000)
	readings(m, expected, values)
	require(not m.read(periodic.DUE, 1) and m.events.count(WATCHDOG) == 2)
	return reports.output(m)


def frame_flags(pair):
	seq = fixture(pair)
	m = seq.m
	# Two bad frames per control pass use a common ten-count history.
	for i in range(5):
		require(not service(seq, (GOOD | FAULT, 0xffffffff)))
		require(m.read(h.ERRORS, 1) == 2*(i+1) and m.read(h.DUTY, 3) == 0xff0000)
		require(m.read(h.DEBUG, 1) == 6)
	require(m.read(h.TICK) == 571)
	out = service(seq, (GOOD | FAULT, 0xffffffff))
	require(out.count(b"marked defect") == 1 and out.count(b"temp sensor defect") == 2)
	second = m.events.index(("write", SELECT[1], 4, 0))
	require(m.events.index(("write", motion.USART3+4, 2, ord("D"))) < second)
	require(b"Disabling all heaters" in out and m.read(h.TICK) == 686)
	require(m.read(h.ERRORS, 1) == 10 and m.read(h.DEBUG, 1) == 14)
	require([m.read(p+0x48, 1) & 8 for p in HEATERS] == [8, 8, 0])
	require(not m.read(h.DUTY, 3) and not any(m.read(p+12) for p in HEATERS))
	require(not service(seq, (GOOD, GOOD)))
	require(m.read(h.TICK) == 800 and m.read(h.ERRORS, 1) == 9)
	require(not m.read(pwm.LATCH, 3) and not m.read(h.DUTY, 3))


def controller(seq, frames, **kwargs):
	pair, m = seq.pair, seq.m
	expected, values = inputs(pair, frames, **kwargs)
	pair.call("manage_heaters", limit=4000000)
	readings(m, expected, values)
	require(m.events.count(WATCHDOG) == 1)
	return reports.output(m)


def late_and_missing(pair):
	seq = fixture(pair)
	m = seq.m
	# Both flags may stay clear for 500 polls and succeed on poll 501.
	require(not controller(seq, (GOOD, GOOD), stalls=500))
	require(m.read(h.FIRST+8) == bits(170) and m.read(h.DUTY, 3) == 0xff00ff)
	for index, receive in product(range(8), (False, True)):
		# Put an error flag in the second byte when it is the failed
		# byte. Both the bit and six temperature bits are lost.
		frames = [GOOD, GOOD]
		tool, byte = divmod(index, 4)
		if byte == 1:
			frames[tool] |= FAULT
		require(not controller(seq, frames, missing=(index,), receive=receive))
		require(m.read(HEATERS[tool]+8) == bits((10, 160, 170, 170)[byte]))
		require(m.read(HEATERS[1-tool]+8) == bits(170))
		require(not m.read(h.ERRORS, 1) and m.read(h.DEBUG, 1) == 6)
		require(m.events.count(("write", DATA, 2, 255)) == (8 if receive else 7))


def disconnected(pair, receive, bed_only):
	seq = fixture(pair)
	m = seq.m
	if bed_only:
		# An unsupported bed select gives zero without any SPI traffic
		# for that channel. Keep the two tool readings valid and at target.
		require(seq.dispatch(b"M104 S170") == b"TargetExtr0:170\r\n")
		require(seq.dispatch(b"M104 S170 T1") == b"TargetExtr1:170\r\n")
	heater = h.BED if bed_only else h.FIRST
	interval = 600000 if bed_only else 60000
	require(m.read(heater+0x54) == interval)

	def check(now):
		# Script the millisecond input around the long watchdog interval.
		# No intermediate cycles or ticks are assumed.
		pair.write(h.TICK, now)
		if bed_only:
			return controller(seq, (GOOD, GOOD))
		return controller(seq, (GOOD, GOOD), missing=range(8), receive=receive)

	for offset in (0, interval-1, interval):
		require(not check(114+offset))
		require(not m.read(h.ERRORS, 1) and m.read(heater+0x4c) == 114)
		require(m.read(heater+0x48, 1) == 2 and not m.read(heater+8))
		require(m.read(h.DUTY+(2 if bed_only else 0), 1) == 255)
		if not bed_only:
			require(m.read(h.DUTY, 3) == 0xffffff)
	for i in range(10):
		require(not check(115+interval+114*i) and m.read(h.ERRORS, 1) == i+1)
		require(m.read(h.DEBUG, 1) == 6)
	out = check(1258+interval)
	require(b"One heater seems decoupled" in out and b"Disabling all heaters" in out)
	require(f"Rise = 0.00 after {1144+interval} ms".encode() in out)
	require(m.read(heater+0x48, 1) & 16 and m.read(h.ERRORS, 1) == 11)
	require(m.read(h.DEBUG, 1) == 14 and not m.read(h.DUTY, 3))
	require(not any(m.read(p+12) for p in HEATERS))


def verify(pair):
	with pair.intercept(*boot.SERVICES):
		frame_flags(pair)
		late_and_missing(pair)
		disconnected(pair, False, False)
		disconnected(pair, True, False)
		disconnected(pair, False, True)
