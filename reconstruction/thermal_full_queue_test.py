"""Queue-full ordering at the heater service boundary and during a hotend wait."""
from itertools import product
from struct import pack, unpack_from

from machine import require
import reports
import thermal_control_test as h
import thermal_linked_motion_test as link
import thermal_periodic_test as periodic
import thermal_pwm_test as pwm
from thermal_linked_waits_test import HOT, ROOM, WARM, TIM4
from thermal_targets_test import CANCEL, bits


def enqueue(pair, e):
	pair.call("probe_move", 0, 0, 0, e, bits(5), 0, 0, 0, limit=6000000)


def fill(pair, geom, head, first, direction=1):
	counts = link.install(pair, geom, head=head, sample=True, steps=(16, 16, 16, 32))
	pair.write(h.CONFIG+5, 1, 1)
	pair.write(h.DERIVED+0x14, 2, 1)
	pair.write(h.FIRST+1, 1, 1)
	pair.write(h.BED+1, 1, 1)
	for e in [first]+[1]*7:
		enqueue(pair, direction*e)
	m = pair.original
	require(not counts[m] and m.read(link.motor.COUNT) == 8)
	require(m.read(link.motor.HEAD) == m.read(link.line.TAIL) == head)
	return counts


def drained(pair, counts, events, head, moves, initial_samples=0):
	events.extend(link.wait(pair))
	m = pair.original
	pulses = sum(abs(e) for e in moves)
	records = [e[1] for e in events if e[0] == "record"]
	require(len(records) == len(moves))
	for move, expected in zip(records, moves):
		require(unpack_from("<I", move, 0x24)[0] == abs(expected))
		require(bool(move[0x10] & 8) == (expected > 0))
	require(link.pulses(events) == (0, 0, 0, pulses))
	require(m.read(link.line.PLANNED+12) == sum(moves) & 0xffffffff)
	require(m.read(link.motor.HEAD) == m.read(link.line.TAIL) == (head+len(moves))%8)
	require(counts[m] == counts[pair.rewrite] == pulses+len(moves))
	require(m.read(pwm.COUNT) == (counts[m]+initial_samples)%64)
	return events


def across_release(pair):
	# A producer can pass the cold check, block on a full queue, then
	# publish after the controller changes temperature or enters dry run.
	for geom, head, first, mode in product((0, 3), (0, 7), (62, 63, 64),
			("warm", "cold", "forced", "bed", "low")):
		direction = -1 if head == 0 else 1
		counts = fill(pair, geom, head, first, direction)
		fault = mode in ("bed", "low")
		hot = {"cold": ROOM, "forced": ROOM, "low": 4092}.get(mode, HOT)
		bed = 2036 if mode == "bed" else WARM
		pair.write(h.MOTION+1, 192 if mode in ("forced", "bed") else 64, 1)
		pair.write(h.ERRORS, 10, 1)
		pair.write(pwm.SAMPLES, pack("<4H", hot, 22, bed, 98))
		pair.write(pwm.TICKS, 326)
		m = pair.original
		events = []
		moves = [direction*first]+[direction]*7
		for e in (7, 5, 3):
			before = counts[m]
			accepted = before < 64 or mode in ("warm", "forced")
			enqueue(pair, direction*e)
			events.extend(m.events)
			if accepted:
				moves.append(direction*e)
			require(m.read(link.line.PLANNED+12) == sum(moves) & 0xffffffff, geom, first, mode, e)
			if e == 7:
				require(counts[m] == first+1)
			if accepted:
				require(m.read(link.motor.COUNT) == 8)
			else:
				# The Cartesian producer waits for space even on a
				# suppressed move. The delta path can return immediately.
				require(m.read(link.motor.COUNT) == (7 if geom == 0 else 8))
			require(bool(m.read(h.DEBUG, 1) & 8) == (fault and counts[m] >= 64))
		require((len(moves) == 11) == (mode in ("warm", "forced")))
		require(m.read(periodic.REPORTS, 1) == 4 and m.read(h.ERRORS, 1) == (10 if fault else 9))
		if fault:
			require(not m.read(h.DUTY, 2) and not m.read(h.BED+12) and not m.read(h.FIRST+12))
		drained(pair, counts, events, head, moves)
		require(m.read(pwm.TICKS) == counts[m]-64 and not m.read(periodic.DUE, 1))
		require(bool(m.read(h.MOTION, 1) & 4) == fault)


def retract_at_capacity(pair):
	# A hotend wait issues an asynchronous retract. With all eight
	# slots in use, its own queue poll runs a second control cycle.
	for geom, head, mode in product((0, 3), (0, 7), ("normal", "fault", "cancel")):
		counts = fill(pair, geom, head, 389)
		pair.write(h.ERRORS, 9 if mode == "fault" else 0, 1)
		pair.write(h.FIRST+8, pack("<2f", 160, 0))
		pair.write(h.TOOLS+0x18, bits(80))
		pair.write(h.TOOLS+0x28, pack("<hhh", 0, 150, 1))
		pair.write(periodic.COUNT, 99, 1)
		m = pair.original
		cycle = m.handlers["q5_receive_commands"]
		seen = set()

		def touch(q, *_):
			if q not in seen:
				seen.add(q)
				bed = 2036 if mode == "fault" else ROOM
				q.write(pwm.SAMPLES, pack("<4H", 744, 13, bed, 27))
				q.write(h.TICK, q.read(h.TICK)+100)
				for _ in range(390):
					link.timer_interrupt(pair, q, "q5_tim4_irq", TIM4)
				bed = 2036 if mode == "fault" else WARM
				q.write(pwm.SAMPLES, pack("<4H", HOT, 13, bed, 27))
			q.events.append(("touch", counts[q], q.read(link.motor.COUNT),
				q.read(h.DEBUG, 1), q.read(h.DUTY, 2)))
			return 1

		def receive(q, *_):
			q.write(h.TICK, q.read(h.TICK)+1)
			if counts[q] == 389 and mode == "cancel":
				q.write(CANCEL, 1, 1)
			cycle(q)

		pair.mock("touch_map", touch)
		pair.mock("receive_commands", receive)
		pair.call("set_hotend_target", bits(200), 0, 1, 1, limit=18000000)
		events = list(m.events)
		out = reports.output(m)
		require(seen == set(pair.machines) and not m.read(CANCEL, 1))
		require(m.read(periodic.REPORTS, 1) == 3)
		require(("touch", 390, 7, 8 if mode == "fault" else 0, 0) in events)
		require((b"Disabling all heaters" in out) == (mode == "fault"))
		require(m.read(h.FIRST+12) == (0 if mode == "fault" else bits(200)))
		moves = [389]+[1]*7+[-32]
		if mode == "normal":
			moves.append(32)
		# Entry into the second producer depends on the debug latch
		# and the queue-space check in the Cartesian path.
		extra = mode == "normal" or (mode == "fault" and geom == 0)
		require(counts[m] == (392 if extra else 390))
		drained(pair, counts, events, head, moves, initial_samples=390)
		require(m.read(pwm.TICKS) == counts[m]-390)


def verify(pair):
	with pair.intercept(*link.SERVICES):
		across_release(pair)
		retract_at_capacity(pair)
