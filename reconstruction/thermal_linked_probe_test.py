"""Run probe moves with real step interrupts and simulated electrical contacts."""
from itertools import product
from struct import pack, unpack

from machine import require
from probe_test import (CONTACT, DERIVED, FLAGS, MIRROR, MOTION, PLANNED, POINTS, REMAINING,
	SWITCH, TOWER, bits, command)
import reports
import thermal_endstop_test as ends
import thermal_linked_motion_test as link
import thermal_delta_test as motor
from thermal_step_pins_test import STEP
from thermal_g32_test import COMMAND, HEIGHT, FEED, TOOLS, MATRIX

HOOKS = (*link.SERVICES, "ascii_command", "home_axes", "settings_store")
PROBE_INPUT = 0x40010808
Z_STEP = ("write", STEP[2], 4, 1)


def install(pair, geometry=3, touch=6, fault=None, head=7, rate=20, feed=50, steps=8,
		limit=40, method=0, shared=False, sample=False, maximum=False):
	counts = link.install(pair, geometry, head=head, rate=rate, sample=sample, steps=(steps,)*4)
	ends.contacts(pair, geometry, 0, previous=0, enabled=63 if shared else 47, probe=1)
	pair.write(DERIVED+0x7e, int(geometry == 3), 1)
	pair.write(MOTION+0x184, limit)
	pair.write(MOTION+0x190, 0)
	pair.write(MOTION+0x11c, 0)
	pair.write(MOTION+0xc4, bits(25))
	pair.write(MIRROR+0x320, pack("<11f", 0, 0, 1, feed, 0, 0, 1, 0, 0, 1, 50))
	pair.write(MIRROR+0x40c, bytes(12))
	pair.write(POINTS+16, bytes([1, 1, 0, 0]))
	pair.write(ends.CONFIG+0xbd, method, 1)
	pair.write(ends.CONFIG+0xe8, bits(2))
	pair.mock("ascii_command", command)
	previous = pair.original.handlers["q5_receive_commands"]
	strokes = {m: [] for m in pair.machines}
	active = dict.fromkeys(pair.machines, False)

	def set_pin(m, state):
		if maximum:
			m.write(ends.PINS[3], int(state))
		elif shared:
			m.write(ends.PINS[2], int(state))
		else:
			m.write(PROBE_INPUT, int(state) << 11)

	def poll(m, *args):
		probing = bool(m.read(FLAGS, 1) & 64)
		sequence = strokes[m]
		if probing and not active[m]:
			sequence.append(0)
		active[m] = probing
		if probing:
			start = touch if isinstance(touch, int) else touch[len(sequence)-1]
			state = sequence[-1] >= start-1 and fault != "missing"
		else:
			state = (fault == "stuck" and bool(sequence)) or fault == "early"
		set_pin(m, state)
		before = len(m.events)
		previous(m, *args)
		if probing:
			sequence[-1] += m.events[before:].count(Z_STEP)

	for m in pair.machines:
		set_pin(m, fault == "early")
	pair.mock("receive_commands", poll)
	return counts, strokes


def measure(pair, n=1, first=0, last=0, **kwargs):
	counts, strokes = install(pair, **kwargs)
	if kwargs.get("maximum"):
		result = pair.call("probe_max", results=1, limit=18000000)
	else:
		result = pair.call("probe_measure", first, last, n, 1, results=1, limit=18000000)
	a, b = pair.machines
	require(counts[a] == counts[b] and strokes[a] == strokes[b])
	require(not a.read(motor.COUNT) and not a.read(motor.ACTIVE, 1))
	return result, counts[a], strokes[a], link.pulses(a.events), reports.output(a)


def repeats(pair):
	# A stable contact is seen on the second sample. The linear driver
	# still runs its pulse loop once after it records the remainder.
	for geom, shared, n, head in product((0, 3), (False, True), (1, 2, 3), (0, 7)):
		result, _, strokes, pulses, text = measure(pair, n=n, geometry=geom, head=head,
			shared=shared, first=1, last=1, touch=(6, 12, 12))
		require(result == bits(1.75) and b"Z-probe:1.75" in text)
		distances = [6]+[12]*(n-1)
		require(strokes == [v+int(not geom) for v in distances])
		total = 2*sum(distances)
		require(pulses == ((total,)*3+(0,) if geom else (0, 0, total+n, 0)))
		m = pair.original
		require(m.read(PLANNED+8) == 0 and not m.read(SWITCH))
		require(m.read(POINTS) == result and m.read(POINTS+17, 1) == 2)
		require(m.events.count(("empty",)) == 2)
		if geom:
			require(m.read(TOWER+8) == m.read(CONTACT) == 15000)


def boundaries(pair):
	for geom, target in product((0, 3), (1, 2, 36, 79, 80)):
		result, _, strokes, _, _ = measure(pair, geometry=geom, touch=target)
		# Setting the pin with only one sample left is too late.
		if target == 80:
			require(result == bits(-888) and strokes == [80])
		else:
			require(result == bits(1+target/8) and strokes == [target+int(not geom)])
			require(pair.original.read(REMAINING) == 80-target)
	for geom, fault, n in product((0, 3), ("early", "missing", "stuck"), (1, 2)):
		result, _, strokes, _, text = measure(pair, geometry=geom, fault=fault, n=n)
		require(result == bits(-888) and b"Error:" in text)
		require(bool(pair.original.read(FLAGS, 1) & 64) == (fault == "missing"))
		require(not pair.original.read(POINTS+19, 1))
		if fault == "early":
			require(not strokes and b"before starting" in text)
		elif fault == "missing":
			require(strokes == [80] and b"Z-probe failed" in text)
		else:
			require((b"repetitive" in text) == (n > 1))


def planes(pair):
	for geom, method in product((0, 3), (0, 1, 2)):
		counts, strokes = install(pair, geometry=geom, method=method, touch=(6, 7, 8, 9))
		m = pair.original
		result = pair.call("probe_plane", 0x2000b000, results=1, limit=30000000)
		require(result == 1 and counts[m] == counts[pair.rewrite])
		expected = (0.25, 0.125, 1.75) if method == 1 else (0.125, 0.25, 1.75)
		require(unpack("<3f", m.cpu.mem_read(0x2000b000, 12)) == expected)
		require(strokes[m] == [i+int(not geom) for i in range(6, 9+int(method != 0))])
		require(not m.read(motor.COUNT) and not m.read(motor.ACTIVE, 1))


def g32(pair):
	for geom, method, fault in product((0, 3), (0, 1, 2), (None, "early", "missing", "stuck")):
		counts, strokes = install(pair, geometry=geom, method=method, fault=fault, touch=(6, 7, 8, 9))
		m = pair.original
		pair.write(TOOLS+4, bytes(12))
		pair.write(COMMAND, 0x404, 2)
		pair.write(COMMAND+32, 2)
		pair.write(FEED, bits(33))
		pair.write(MOTION+0x4c, pack("<8f", 500, 300, 240, 1500, 800, 400, 180, 1300))
		pair.write(MOTION+0x148, bits(95))
		pair.write(MIRROR+0x371, bits(235))
		pair.write(MIRROR+0x385, pack("<3f", 210, 330, 90))
		pair.write(MIRROR+0x39d, bits(92))
		pair.mock("home_axes", lambda m, x, y, z, _: m.events.append(("home", x, y, z)))
		pair.mock("settings_store", lambda m, x, *_: m.events.append(("store", x, m.read(HEIGHT))))
		result = pair.call("g32_level", COMMAND, results=1, limit=30000000)
		require(result == int(fault is None) and counts[m] == counts[pair.rewrite])
		require(m.events.count(("home", 1, 1, 1)) == (1+result if geom else 0))
		require(not m.read(motor.COUNT) and not m.read(motor.ACTIVE, 1))
		require(strokes[m] == strokes[pair.rewrite])
		require((b"autoleveling canceled" in reports.output(m)) == bool(fault))
		require(sum(e[0] == "store" for e in m.events) == result)
		if result:
			height = (196 if geom else 202) + (0.125 if method else 0)
			require(("store", 0, bits(height)) in m.events)
			require(m.read(FEED) == bits(33) and m.read(FLAGS, 1) & 32)
			require(m.read(PLANNED+8) == (17 if method else 16))
			require(b"Transformation matrix:" in reports.output(m))
			rotation = unpack("<9f", m.cpu.mem_read(MATRIX, 36))
			for i in range(0, 9, 3):
				require(abs(sum(a*a for a in rotation[i:i+3])-1) < 0.000001)
		else:
			require(m.read(FEED) == bits(50) and not m.read(FLAGS, 1) & 32)


def maximum(pair):
	for geom, target in product((0, 3), (1, 6, 36, 40, 41, 79, 80)):
		result, _, strokes, pulses, text = measure(pair, geometry=geom, maximum=True, touch=target)
		m = pair.original
		if target == 80:
			require(result == bits(-888) and b"z-max homing failed" in text)
			require(strokes == [80] and m.read(FLAGS, 1) & 64 and m.read(PLANNED+8) == 80)
			continue
		require(strokes == [target+int(not geom)] and m.read(REMAINING) == 80-target)
		# Stock uses the remainder as the delta travel, then generates a
		# return from the planned tower endpoint of the entire search.
		if geom:
			require(result == bits((80-target)/8) and pulses == (160-target,)*3+(0,))
			require(m.read(PLANNED+8) == (2*target-80) & 0xffffffff)
			require(m.read(TOWER+8) == 15000+2*target-80)
			require(m.read(CONTACT) == 15000+3*target-160)
		else:
			require(result == bits(target/8) and pulses == (0, 0, target*2+1, 0))
			require(m.read(PLANNED+8) == 0)


def heat_during_return(pair):
	# A TIM4 control cycle falls on the upward stroke of the search.
	heater = link.heaters
	pwm = link.pwm
	for geom, bad in product((0, 3), (False, True)):
		counts, strokes = install(pair, geometry=geom, touch=40, sample=True)
		pair.write(heater.DERIVED+0x14, 2, 1)
		pair.write(heater.FIRST+1, 1, 1)
		pair.write(heater.BED+1, 1, 1)
		pair.write(heater.ERRORS, 10, 1)
		pair.write(pwm.TICKS, 326)
		pair.write(pwm.SAMPLES, pack("<4H", 0 if bad else 3900, 13, 3800, 27))
		result = pair.call("probe_measure", 0, 0, 1, 0, results=1, limit=18000000)
		m = pair.original
		require(result == bits(6) and counts[m] == counts[pair.rewrite] == 87)
		require(strokes[m] == [40+int(not geom)] and not m.read(motor.COUNT))
		require(m.read(heater.DUTY, 2) == (0 if bad else 0xeded))
		require((b"Disabling all heaters" in reports.output(m)) == bad)
		require(bool(m.read(heater.DEBUG, 1) & 8) == bad)


def verify(pair):
	with pair.intercept(*HOOKS):
		heat_during_return(pair)
		maximum(pair)
		repeats(pair)
		boundaries(pair)
		planes(pair)
		g32(pair)
