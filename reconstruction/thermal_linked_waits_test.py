"""Run thermal waits, timer sampling, control and queued extrusion together."""
from itertools import product
from struct import pack, unpack

from machine import require
import reports
import thermal_control_test as h
import thermal_linked_motion_test as link
import thermal_periodic_test as periodic
import thermal_pwm_test as pwm
from thermal_targets_test import CANCEL, bits

STARTED = 0x200020e4
TIM4 = 0x40000800
WATCHDOG = ("write", 0x40003000, 4, 0xaaaa)
ROOM = 3912
HOT = 436
WARM = 3428


def value(m, addr):
	return unpack("<f", m.cpu.mem_read(addr, 4))[0]


def prepare(pair, samples, geom=3, current=25, hold=0, retract=0, cancel=0, now=59001, tools=1):
	# A touch poll every 100 passes is an interrupt scheduling point.
	# Each tuple gives the millisecond increment and two DMA inputs.
	link.install(pair, geom, sample=True, steps=(16, 16, 16, 32))
	second = h.BED if tools == 1 else h.FIRST+0x9c
	if tools == 2:
		pair.write(h.CONFIG+0x74, bytes([2, 0]))
		h.heater(pair, second, 1, 25, -60)
	pair.write(h.CONFIG+5, 1, 1)
	pair.write(h.DERIVED+0x14, 2, 1)
	pair.write(h.MOTION+1, 64, 1)
	pair.write(h.FIRST+1, 1, 1)
	pair.write(second+1, 1, 1)
	pair.write(h.FIRST+8, pack("<2f", current, 0))
	pair.write(h.TOOLS+0x18, bits(80))
	pair.write(h.TOOLS+0x28, pack("<hhh", hold, 150, retract))
	pair.write(h.TICK, now)
	pair.write(STARTED, 123)
	pair.write(periodic.COUNT, 99, 1)
	pair.write(periodic.REPORTS, 5, 1)
	steps = dict.fromkeys(pair.machines, 0)
	touch = pair.original.handlers["q5_touch_map"]
	trailing = set()

	def poll(m, *_):
		# The second touch poll follows the heater controller in the
		# same pass. Capture both channels before the next interrupt.
		if m in trailing:
			trailing.remove(m)
			snapshot = tuple((m.read(x+4, 2), m.read(x+8), m.read(x+12),
				m.read(x+0x48, 1), m.read(h.DUTY+i, 1)) for i, x in enumerate((h.FIRST, second)))
			m.events.append(("control", steps[m], m.read(h.TICK), m.read(h.ERRORS, 1),
				m.read(link.motor.COUNT), snapshot))
			if cancel == steps[m]:
				m.write(CANCEL, 1, 1)
			return 1

		i = steps[m]
		require(i < len(samples), "Unexpected wait", i, m.read(h.TICK), value(m, h.FIRST+8),
			value(m, h.FIRST+12), value(m, second+8), value(m, second+12))
		elapsed, a, b = samples[i]
		m.write(h.TICK, (m.read(h.TICK)+elapsed) & 0xffffffff)
		m.write(pwm.SAMPLES, pack("<4H", a, 13 if tools == 1 else b, b if tools == 1 else 17, 27))
		require(not m.read(periodic.DUE, 1) and not m.read(pwm.TICKS))
		for _ in range(390):
			link.timer_interrupt(pair, m, "q5_tim4_irq", TIM4)
		require(m.read(periodic.DUE, 1) == 1 and not m.read(pwm.TICKS))
		require(m.read(pwm.COUNT) == (i+1)*390 % 64)
		require(m.read(pwm.FILTERED, 2) == a & ~3 and m.read(pwm.FILTERED+2, 2) == b & ~3)
		steps[m] += 1
		trailing.add(m)
		return 1

	pair.mock("touch_map", poll)

	def finish():
		m = pair.original
		pair.mock("touch_map", touch)
		count = len(samples)
		require(steps[m] == steps[pair.rewrite] == count and not trailing, steps, count)
		out = reports.output(m)
		require(m.events.count(WATCHDOG) == count+out.count(b"T:"), out, m.events.count(WATCHDOG))
		require(not m.read(periodic.DUE, 1))
		require(m.read(periodic.REPORTS, 1) == 5-count%5)
		require(sum(e[0] == "refresh_screen" for e in m.events) == count//5)
		require(sum(e[0] == "transfer_poll" for e in m.events) == count)
		return m, out, [e[1:] for e in m.events if e[0] == "control"]

	return finish


def shutdown_phase(pair):
	# A fresh bed fault arrives with the next hotend phase at 194.
	# The controller clears the requested duty. The current PWM period
	# still uses its latch, even for the full-on special case of 255.
	high = ("write", 0x40011010, 4, 8)
	low = ("write", 0x40011014, 4, 8)
	for duty in (0, 1, 193, 194, 237, 254, 255):
		finish = prepare(pair, [(50, ROOM, 2036)])
		pair.write(h.ERRORS, 10, 1)
		pair.write(h.DUTY, duty, 1)
		pair.write(pwm.PHASE+1, 60, 1)
		pair.call("set_hotend_target", bits(200), 0, 1, 1, limit=2000000)
		m, out, _ = finish()
		require(b"Heated bed exceeded" in out and not m.read(h.DUTY, 2))
		require(m.read(pwm.LATCH, 1) == duty and m.read(pwm.PHASE+1, 1) == 194)
		transitions = [e for e in m.events if e in (high, low)]
		require(transitions[-1] == (high if duty >= 194 else low))
		stops = []
		for n in range(1, 65):
			pair.write(TIM4+16, 1, 2)
			pair.call("tim4_irq")
			require(high not in m.events)
			stops.extend([n]*m.events.count(low))
		expected = [duty-193, 63] if 194 <= duty < 255 else [63]
		require(stops == expected and not m.read(pwm.LATCH, 1), duty, stops)


def boundaries(pair):
	# A type 1 reading of 3760 gives exactly 40 degrees. The next
	# representable target above 41 requires an additional cycle.
	for target, cycles in ((bits(29), 0), (bits(41), 1), (bits(41)+1, 2)):
		finish = prepare(pair, [(500, ROOM, 3760), (500, ROOM, 3744)][:cycles])
		pair.write(h.BED+12, bits(0))
		pair.call("set_bed_target", target, 1)
		require(pair.original.read(h.DUTY+2, 1) == 255 and pair.original.read(h.BED+12) == target)
		pair.call("wait_heater", h.BED, limit=2000000)
		m, out, trace = finish()
		require(not out)
		if cycles:
			require(trace[0][4][1][:2] == (332, bits(40)))
			require(abs(value(m, h.BED+8)-value(m, h.BED+12)) <= 1)
	for current, target, cycles in ((25, 40, 0), (198.01, 200, 0), (198, 200, 1), (202, 200, 1)):
		finish = prepare(pair, [(100, HOT, ROOM)]*cycles, current=current)
		pair.call("set_hotend_target", bits(target), 0, 1, 1, limit=2000000)
		m, out, _ = finish()
		require(out == f"TargetExtr0:{target}\n".encode() and m.read(STARTED) == 59001+100*cycles)
	for tools in (1, 2):
		# The second target has already been restored when the first
		# report is emitted 1001 ms after the wait starts, across wrap.
		frames = [(1000, ROOM, ROOM), (1, 744, 3380), (500, HOT, 3380)]
		if tools == 2:
			frames.append((300, HOT, WARM))
		finish = prepare(pair, frames, tools=tools, now=0xfffffffe)
		pair.write(h.FIRST+12, bits(-200))
		pair.call("wait_hotends", limit=6000000)
		m, out, trace = finish()
		require(out.startswith(b"T:170.00 /200 ") and out.count(b"T:") == 1)
		require(trace[0][4][0][2] == bits(200) and trace[0][4][1][2] == bits(60))
		require(trace[0][1] == 998 and trace[1][1] == 999)
		require((b"T1:62.02 /60" in out) == (tools == 2))
		require(m.read(h.FIRST+12) == bits(200))


def hold_and_retract(pair):
	for geom, (start, final, cancel, pulses) in product((0, 3), (
			(25, 744, 0, 64), (25, ROOM, 0, 32), (220, 308, 0, 0),
			(25, 744, 1, 0), (25, 744, 2, 32), (25, 744, 3, 32))):
		# The hold starts at the time read before the second service.
		# Drift out of band until that deadline, then advance one tick.
		frames = [(100, 744 if start == 25 else 308, ROOM), (250, HOT, WARM),
			(750, final, WARM), (1, final, WARM)]
		finish = prepare(pair, frames[:cancel or 4], geom, current=start, retract=1,
			hold=1, cancel=cancel, now=0xffffff00)
		pair.call("set_hotend_target", bits(200), 0, 1, 1, limit=8000000)
		m, out, trace = finish()
		require(not m.read(CANCEL, 1) and m.read(STARTED) == (123 if cancel else 845))
		require(m.read(h.FIRST+12) == bits(200) and out.startswith(b"TargetExtr0:200\n"))
		require(bool(trace[-1][3]) == (start == 25 and cancel != 1))
		if not cancel:
			require(trace[2][1] == 844 and trace[3][1] == 845)
			require(abs(value(m, h.FIRST+8)-200) >= 20 and out.count(b"T:") == 1)
		# Cancellation leaves the retract queued. A cold last sample
		# also suppresses the return move at the normal extrusion check.
		require(m.read(link.line.PLANNED+12) == (0xffffffe0 if pulses == 32 else 0))
		require(link.pulses(link.wait(pair)) == (0, 0, 0, pulses))


def protection(pair):
	# Reach the limits from a clean counter using only the two DMA
	# inputs and the elapsed time. Cancel two waits after the fault.
	cases = (
		("low", [(50, 4092, ROOM)]*12, 0, 12, 1, b"temp sensor defect"),
		("bed", [(50, ROOM, 2036)]*11, 0, 0, 5, b"Heated bed exceeded"),
		("rise", [(1001, ROOM, ROOM)]*12, 0, 0, 3, b"Rise = 0.00 after 11011 ms"),
		("hold", [(100, HOT, ROOM)]+[(1001, 188, ROOM)]*11, 60, 12, 0, b"Could not hold"),
	)
	for name, frames, hold, cancel, notice, reason in cases:
		finish = prepare(pair, frames, hold=hold, cancel=cancel)
		pair.write(h.FIRST+0x54, 1000)
		pair.call("set_hotend_target", bits(200), 0, 1, 1, limit=30000000)
		m, out, trace = finish()
		coupling = name in ("rise", "hold")
		counts = list(range(12)) if coupling else [min(10, i+1) for i in range(len(trace))]
		require([record[2] for record in trace] == counts)
		shutdown = 11 if coupling else 10
		require(all(record[4][0][2] == bits(200) for record in trace[:shutdown]))
		for record in trace[shutdown:]:
			require(all(not state[2] and not state[4] for state in record[4]))
		sensor = h.BED if name == "bed" else h.FIRST
		require(m.read(sensor+0x48, 1) & (16 if coupling else 8))
		require(m.read(h.DEBUG, 1) & 8 and m.read(h.MOTION, 1) & 4)
		require(m.read(h.NOTICE, 1) == 1 and m.read(h.NOTICE+notice, 1) == 1)
		require(not m.read(CANCEL, 1) and m.read(STARTED) == 123)
		require(reason in out and out.count(b"Disabling all heaters") == 1)

	# An in-progress bed wait does not re-check the entry dry-run
	# condition. It returns when a new sample reaches the zero target.
	finish = prepare(pair, [(100, ROOM, 2036), (100, ROOM, WARM), (100, ROOM, 4012)], cancel=1)
	pair.write(h.ERRORS, 10, 1)
	pair.call("wait_heater", h.BED, limit=8000000)
	m, out, trace = finish()
	require(b"Heated bed exceeded" in out and m.read(CANCEL, 1) == 1)
	require(all(not e[4][1][2] for e in trace))
	require(0 < value(m, h.BED+8) < 1 and m.read(h.DEBUG, 1) & 8)
	pair.write(h.BED+12, bits(60))
	pair.call("wait_heater", h.BED)
	require(not m.events)


def verify(pair):
	with pair.intercept(*link.SERVICES):
		boundaries(pair)
		hold_and_retract(pair)
		protection(pair)
		shutdown_phase(pair)
