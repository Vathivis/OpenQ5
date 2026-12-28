"""Motion, thermal faults, stop handling and recovery in one RAM state."""
from itertools import product
from struct import pack

from machine import require
import reports
from receiver import SLOT
from stop_test import FATAL, MESSAGE, MOTION
import thermal_control_test as h
import thermal_linked_motion_test as link
import thermal_periodic_test as periodic
import thermal_pwm_test as pwm
from thermal_linked_waits_test import HOT, ROOM, WARM, TIM4
from thermal_targets_test import bits

DISABLED = b"Disabling all heaters"
DRY = b"Printer set into dry run mode until restart!"
CHANNELS = (h.FIRST, h.BED)


def command(pair, number, s=None, p=None):
	# A fresh parsed command. Use the real outer dispatcher. No input
	# parser, external SD calls or command replay redirects are needed.
	fields = 2 | (1024 if s is not None else 0) | (2048 if p is not None else 0)
	pair.write(SLOT, bytes(0x5c))
	pair.write(SLOT, fields, 2)
	pair.write(SLOT+6, number, 2)
	pair.write(SLOT+32, pack("<ii", s or 0, p or 0))
	pair.call("dispatch_command", SLOT, limit=5000000)
	return reports.output(pair.original)


def setup(pair, geometry, hot, bed):
	counts = link.install(pair, geometry, steps=(16, 16, 16, 32), sample=True)
	pair.write(h.CONFIG+5, 1, 1)
	pair.write(h.DERIVED+0x14, 2, 1)
	pair.write(h.MOTION+1, 64, 1)
	for channel in CHANNELS:
		pair.write(channel+1, 1, 1)
	pair.write(h.ERRORS, 10, 1)
	pair.write(pwm.SAMPLES, pack("<4H", hot, 22, bed, 98))
	pair.write(pwm.TICKS, 326)
	pair.write(MESSAGE, b"offline stop\0")
	pair.write(MOTION+0x1a8, 0)
	pair.write(MOTION+0xc4, bits(10))
	pair.call("probe_move", 0, 0, 0, 80, bits(10), 0, 0, 0)
	return counts


def pwm_events(pair, n):
	writes = []
	for _ in range(n):
		pair.write(TIM4+16, 1, 2)
		pair.call("tim4_irq")
		writes.extend(e for e in pair.original.events if e[0] == "write")
	return writes


def require_zero(m):
	require(not m.read(h.DUTY, 2))
	require(all(not m.read(channel+12) for channel in CHANNELS))


def trips(pair):
	for geom, (hot, bed, channel, watch) in product((0, 3), (
			(4092, WARM, h.FIRST, 0), (0, WARM, h.FIRST, 0),
			(HOT, 2036, h.BED, 0), (HOT, 4092, h.BED, 0),
			(ROOM, WARM, h.FIRST, 2), (ROOM, WARM, h.FIRST, 4))):
		counts = setup(pair, geom, hot, bed)
		m = pair.original
		if watch:
			pair.write(h.FIRST+0x48, watch, 1)
			pair.write(h.FIRST+0x4c, pack("<IfI", m.read(h.TICK)-1001, 25 if watch == 2 else 210, 1000))
		events = link.wait(pair)
		require(counts[m] == 81 and link.pulses(events) == (0, 0, 0, 80))
		require(reports.output(m).count(DISABLED) == 1 and m.read(channel+0x48, 1) & (16 if watch else 8))
		require(m.read(h.MOTION, 1) & 4 and m.read(h.DEBUG, 1) & 8)
		require_zero(m)
		for args in ((104, 190), (109, 200), (140, 55)):
			out = command(pair, *args)
			require(DRY in out and (b"marked decoupled" if watch else b"marked defect") in out)
			require_zero(m)
		require(not command(pair, 190, 60))
		require(b" /0 B:" in command(pair, 105))
		pair.write(MOTION+0x1a4, bits(15))
		pair.call("fatal_stop", MESSAGE, limit=2000000)
		require(m.read(FATAL) == MESSAGE and b"fatal:offline stop" in reports.output(m))
		before = [m.read(x+0x48, 1) for x in CHANNELS]
		require(b"Continue from fatal state" in command(pair, 999))
		require(not m.read(FATAL) and m.read(h.ERRORS, 1) == (11 if watch else 10))
		require([m.read(x+0x48, 1) for x in CHANNELS] == [flags & 0xe6 for flags in before])
		require(m.read(h.MOTION, 1) & 4 and m.read(h.DEBUG, 1) & 8)
		require_zero(m)
		# Deliver an entire fresh sample window. The subsequent direct
		# passes exercise decay of the shared counter at that reading.
		pair.write(pwm.SAMPLES, pack("<4H", HOT, 13, WARM, 27))
		pwm_events(pair, 390-m.read(pwm.TICKS))
		pair.call("periodic_service")
		require(m.read(h.ERRORS, 1) == (10 if watch else 9))
		for _ in range(11):
			pair.call("manage_heaters")
		require(not m.read(h.ERRORS, 1))
		for args in ((104, 190), (140, 55)):
			out = command(pair, *args)
			require(DRY in out and b"marked" not in out)
		require_zero(m)
		require(m.read(h.MOTION, 1) & 4 and m.read(h.DEBUG, 1) & 8)
		pair.call("probe_move", 0, 0, 0, 16, bits(10), 1, 0, 0)
		require(link.E_HIGH not in m.events and not m.read(link.motor.COUNT))


def fatal_without_thermal_trip(pair):
	for geom, ceiling in product((0, 3), (15, 16)):
		counts = setup(pair, geom, ROOM, ROOM)
		pair.write(MOTION+0x1a4, bits(ceiling))
		pair.call("fatal_stop", MESSAGE, limit=25000000)
		m = pair.original
		require(m.read(FATAL) == MESSAGE and b"heaters disabled" in reports.output(m))
		require(not m.read(link.motor.COUNT) and not m.read(h.DEBUG, 1))
		lift = 160 if ceiling == 16 else 0
		xy = lift if geom == 3 else 0
		require(link.pulses(m.events) == (xy, xy, lift, 80))
		require(counts[m] == (242 if lift else 81))
		require(m.read(h.MOTION, 2) & 0x805 == 1)
		require(m.read(h.FIRST+12) == bits(210) and m.read(h.BED+12) == bits(60))
		require(m.read(h.DUTY, 2) == 0xeded)

		# Observe the next rising edges after the fatal message. The
		# motor-only path retained both targets and requested duties.
		writes = pwm_events(pair, 257-m.read(pwm.PHASE+1, 1))
		for port, mask in pwm.PORTS[:2]:
			require(("write", port, 4, mask) in writes)
		require(m.read(pwm.LATCH, 2) == 0xeded)
		require(b"Continue from fatal state" in command(pair, 999))
		require(not m.read(FATAL) and m.read(h.DUTY, 2) == 0xeded)
		pair.call("stop_machine", 0, limit=2000000)
		require(m.read(h.MOTION, 2) & 0x801 == 0x801)
		require(not m.read(h.FIRST+12) and not m.read(h.BED+12))
		require(m.read(h.DUTY, 2) == 0xeded)
		pair.call("manage_heaters")
		require_zero(m)
		writes = pwm_events(pair, 256)
		for port, mask in pwm.PORTS[:2]:
			require(("write", port, 4, mask) not in writes and ("write", port+4, 4, mask) in writes)
		require(not m.read(pwm.LATCH, 2))


def during_command(pair):
	# A thermal fault occurs after the handler has checked its entry
	# conditions but before its motion wait returns.
	for geom, args in product((0, 3), ((104, 200, 1), (104, 0), (109, 200), (190, 60))):
		hot, bed = (0, WARM) if args[0] == 190 else (HOT, 2036)
		counts = setup(pair, geom, hot, bed)
		m = pair.original
		out = command(pair, *args)
		require(counts[m] == 81 and link.pulses(m.events) == (0, 0, 0, 80))
		require(m.read(h.MOTION, 1) & 4 and m.read(h.DEBUG, 1) & 8)
		bed_command = args[0] == 190
		label = b"TargetBed:" if bed_command else b"TargetExtr0:"
		require(DISABLED in out and out.index(DISABLED) < out.index(label))
		requested = (0, 60) if bed_command else (args[1], 0)
		for x, target in zip(CHANNELS, requested):
			require(m.read(x+12) == bits(target))
		require(not m.read(h.DUTY, 2))
		require(m.read(h.DUTY+2, 1) == (255 if bed_command else 0))
		pair.call("manage_heaters")
		require(not m.read(h.DUTY, 2))
		require(DRY in command(pair, 104, 175))
		require(not m.read(h.DUTY, 2))


def verify(pair):
	with pair.intercept(*link.SERVICES):
		trips(pair)
		fatal_without_thermal_trip(pair)
		during_command(pair)
