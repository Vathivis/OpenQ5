"""Run thermal startup with reconstructed C globals and an independent EEPROM."""
from struct import pack

from machine import require
import reports
from sd_browser_page import continuation
from startup_test import constructor_boundary
import thermal_control_test as h
import thermal_periodic_test as periodic
import thermal_pwm_test as pwm
import thermal_startup_channels_test as boot
from thermal_linked_faults_test import command
from thermal_linked_waits_test import HOT, ROOM, WARM, TIM4
from thermal_sensor_test import SPI
from thermal_targets_test import bits

STEPPER_TIMEOUT = 0x20000ccc


def initialize(pair):
	# The rewrite machine receives no stock initializer or table data.
	# Each side stops before the unknown third constructor.
	pair.reset(bytes([0x5a])*65536)
	with constructor_boundary(pair, extra_frame=8) as hits:
		pair.call("load_runtime", 0, limit=600000)
		require(hits == [0x730f0, 0x730f4, 0x730f8])
	m = pair.original
	require(m.read(boot.CPU_HZ) == 72000000 and m.read(STEPPER_TIMEOUT) == 360000)
	require(m.read(h.DEBUG, 1) == 6 and m.read(h.TUNE, 1) == 255)
	require(m.read(periodic.REPORTS, 1) == 5 and m.read(periodic.BUSY+4) == 2000)
	require(not m.read(pwm.COUNT) and not m.read(h.DUTY, 8))
	require(m.read(0x200028b6, 2) == 0x5a5a and m.read(0x2000ce8c) == 0x5a5a5a5a)


def board(pair, image, *, profile=None, buffered=False):
	initialize(pair)
	memory, _ = boot.fixture(pair, image, profile, initialized=True, buffered=buffered)
	boot.start(pair)
	m = pair.original
	require(memory[m] == memory[pair.rewrite] == m.cpu.mem_read(boot.MIRROR, 2048))
	require(reports.output(m).startswith(b"start\n" if buffered else b"start\r\n"))
	return bytes(memory[m])


def timers(pair):
	with continuation(pair, "printer_setup", 0x16ad8, "printer_setup_continue", {}, frame=72) as block:
		block.call("printer_setup")
	m = pair.original
	for timer in boot.TIMERS:
		boot.check(m, timer)
	pair.write(SPI+8, 3, 2)
	require(not m.read(h.TICK) and not m.read(periodic.DUE, 1))


def observed(m):
	fields = ((h.TOOLS, 0x9c), (h.BED, 0x58), (h.TABLE, 0x28), (h.CONFIG, 0x15c),
		(h.DERIVED, 0x98), (pwm.FILTERED, 6), (pwm.SUM, 12), (h.DUTY, 8))
	return tuple(bytes(m.cpu.mem_read(addr, size)) for addr, size in fields)


def defaults(pair):
	m = pair.original
	memory, _ = boot.fixture(pair, bytes(2048))
	boot.start(pair)
	synthetic = bytes(memory[m])
	records = boot.channels(pair, None, (0, 2))
	manual = observed(m)
	boot.first_samples(pair, records, (0, 2))
	after = observed(m)
	require(m.read(h.DEBUG, 1) == m.read(periodic.REPORTS, 1) == 0)

	persistent = board(pair, bytes(2048), buffered=True)
	records = boot.channels(pair, None, (0, 2))
	require(observed(m) == manual)
	boot.first_samples(pair, records, (0, 2))
	require(observed(m) == after)
	require(m.read(h.DEBUG, 1) == 6 and m.read(periodic.REPORTS, 1) == 5)
	changed = [i for i, (a, b) in enumerate(zip(synthetic, persistent)) if a != b]
	require(changed == [83, 84, 85, 104])
	require(persistent[83:87] == pack("<I", 360000) and synthetic[83:87] == bytes(4))
	require((synthetic[104], persistent[104]) == (243, 182))
	return persistent


def control_cycle(pair, index, hot, bed):
	m = pair.original
	pair.write(pwm.SAMPLES, pack("<4H", hot, 13, bed, 27))
	# Schedule at the ratio of the two programmed periods. Both
	# simulated counters advance on the same 72 MHz clock here.
	period = (m.read(TIM4+0x28, 2)+1)*(m.read(TIM4+0x2c, 2)+1)
	millisecond = m.read(0xe000e014)+1
	require(period == 21109 and millisecond == 72000)
	remainder = index*390*period % millisecond
	for _ in range(390):
		pair.write(TIM4+16, 1, 2)
		pair.call("tim4_irq")
		remainder += period
		if remainder >= millisecond:
			pair.call("systick_irq")
			remainder -= millisecond
	require(m.read(h.TICK) == (index+1)*390*period//millisecond)
	require(m.read(periodic.DUE, 1) == 1 and not m.read(pwm.TICKS))
	require(m.read(pwm.FILTERED, 2) == hot and m.read(pwm.FILTERED+2, 2) == bed)
	pair.call("periodic_service", limit=3000000)
	require(not m.read(periodic.DUE, 1) and m.read(periodic.REPORTS, 1) == 5-(index+1)%5)
	require(any(e[0] == "read" and e[1] == SPI+8 for e in m.events))
	return reports.output(m)


def heating(pair, image):
	m = pair.original
	for buffered, bad in ((False, 4092), (True, 0)):
		require(board(pair, image, buffered=buffered) == image)
		require(not any(e[0] == "store" for e in m.events))
		boot.channels(pair, None, (0, 2))
		timers(pair)
		require(m.read(h.FIRST+0x54) == 60000 and m.read(h.BED+0x54) == 600000)
		newline = b"\n" if buffered else b"\r\n"
		require(command(pair, 104, 200) == b"TargetExtr0:200"+newline)
		require(command(pair, 140, 65) == b"TargetBed:65"+newline)
		require(not command(pair, 203, 1))
		for i, (hot, bed) in enumerate([(ROOM, ROOM), (744, WARM), (HOT, WARM), (428, WARM),
				(ROOM, ROOM)]+[(bad, WARM)]*12):
			out = control_cycle(pair, i, hot, bed)
			require((b"T:" in out) == (i in (4, 9, 14)))
			require((b"Disabling all heaters" in out) == (i == 15))
			require(m.read(h.ERRORS, 1) == max(0, min(10, i-4)))
			if i < 15:
				require(m.read(h.DEBUG, 1) == 6 and not m.read(h.MOTION, 1) & 4)
				require(m.read(h.FIRST+12) == bits(200) and m.read(h.BED+12) == bits(65))
				power = 0 if i in (2, 3) or (i >= 5 and not bad) else 255
				require(m.read(h.DUTY, 2) == 0xff00+power)
			else:
				require(m.read(h.DEBUG, 1) == 14 and m.read(h.MOTION, 1) & 4)
				require(not m.read(h.DUTY, 2) and not m.read(h.FIRST+12) and not m.read(h.BED+12))
		require(m.read(h.TICK) == 1943 and not m.read(pwm.LATCH, 2))
		require(m.read(h.FIRST+0x48, 1) & 8 and m.read(h.NOTICE+(1 if bad else 2), 1))
		require(b"dry run mode" in command(pair, 104, 180))


def verify(pair):
	with pair.intercept(*boot.SERVICES):
		heating(pair, defaults(pair))
