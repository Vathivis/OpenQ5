"""Run queue producers, wait loops, heaters and step interrupts on the same RAM."""
from itertools import product
from struct import pack

from machine import EXIT, FLASH, REGS, SRAM, DATA, require
from unicorn import arm_const as arm
import reports
import thermal_arc_move_test as arc
import thermal_cartesian_test as line
import thermal_control_test as heaters
import thermal_delta_producer_test as delta
import thermal_delta_test as motor
import thermal_endstop_test as ends
import thermal_periodic_test as periodic
import thermal_probe_move_test as probe
import thermal_pwm_test as pwm
import thermal_stepper_test as timer
from thermal_remainder_test import bits
from thermal_step_pins_test import STEP

SERVICES = ("receive_commands", "buffer_write", "nv_read", "nv_write", *periodic.SERVICES)
E_HIGH = ("write", 0x40011410, 4, 64)
E_LOW = ("write", 0x40011414, 4, 64)


def timer_interrupt(pair, m, key="q5_tim2_irq", base=timer.TIM2):
	# A simulated input poll is the interrupt scheduling point. Preserve
	# foreground registers and allow the ISR to change RAM and devices.
	u = m.cpu
	entry = FLASH+pair.offsets[key] if m is pair.original else pair.entries[key]
	require(u.reg_read(arm.UC_ARM_REG_PRIMASK) == 0)
	saved = u.context_save()
	before = u.reg_read(arm.UC_ARM_REG_SP)
	regs = [u.reg_read(r) for r in REGS[4:12]]
	try:
		m.write(base+0x10, 1, 2)
		sp = (before-32) & ~7
		require(sp >= SRAM+DATA)
		u.reg_write(arm.UC_ARM_REG_SP, sp)
		u.reg_write(arm.UC_ARM_REG_LR, EXIT | 1)
		u.emu_start(entry | 1, EXIT, count=200000)
		require(u.reg_read(arm.UC_ARM_REG_PC) == EXIT and u.reg_read(arm.UC_ARM_REG_SP) == sp)
		require([u.reg_read(r) for r in REGS[4:12]] == regs)
		require(u.reg_read(arm.UC_ARM_REG_PRIMASK) == 0)
	finally:
		u.context_restore(saved)


def install(pair, geometry=3, head=7, rate=20, single=0, sample=False, **kwargs):
	periodic.setup(pair, 1, 1)
	delta.setup(pair, geometry, single, head=head, rate=rate, pattern=0, **kwargs)
	pair.write(motor.REPEAT, 1)
	pair.write(motor.INTERVAL, 8523)
	pair.write(ends.HIT, pack("<3i", -1, -1, -1))
	pair.write(probe.TOOL+0x38, bits(220))
	pair.write(motor.CONFIG+0x60, bits(150))
	pair.write(motor.CONFIG+0x74, 1, 1)
	pair.write(motor.CONFIG+0x76, bytes((1, 0, 1, 1)))
	pair.write(line.DERIVED+0x31, 4, 1)
	pair.write(line.MOTION+0x144, bits(10000))
	pair.write(line.MOTION+0x1a4, bits(200))
	pair.write(line.MOTION+0x1b0, 100)
	pair.write(periodic.REPORTS, 5, 1)
	timer.timer_state(pair, int(geometry == 3))
	pair.call("init_tim2")
	if sample:
		pair.call("init_tim4")
	counts = dict.fromkeys(pair.machines, 0)

	def receive(m, *_):
		counts[m] += 1
		require(counts[m] <= 4096, "Queue did not drain")
		head = m.read(motor.HEAD)
		active = m.read(motor.ACTIVE, 1)
		pending = m.read(motor.COUNT)
		m.events.append(("irq", head, pending, active))
		if pending and not active:
			# Check the complete record before the consumer overwrites it.
			m.events.append(("record", bytes(m.cpu.mem_read(motor.slot(head), 0x198))))
		timer_interrupt(pair, m)
		if sample:
			timer_interrupt(pair, m, "q5_tim4_irq", 0x40000800)

	pair.mock("receive_commands", receive)
	return counts


def wait(pair):
	pair.call("wait_motion", limit=12000000)
	m = pair.original
	require(m.read(motor.COUNT) == 0 and not m.read(motor.ACTIVE, 1))
	require(not m.read(motor.MOVE))
	return list(m.events)


def pulses(events):
	result = [events.count(("write", pin, 4, 1)) for pin in STEP]
	for axis, pin in enumerate(STEP):
		require(events.count(("write", pin, 4, 0)) >= result[axis])
	require(events.count(E_LOW) >= events.count(E_HIGH))
	return (*result, events.count(E_HIGH))


def backpressure(pair):
	for geom, head, direction in product((0, 3), (0, 7), (-1, 1)):
		counts = install(pair, geom, head)
		# Fill every slot, then queue one more move from inside a wait.
		for i in range(8):
			pair.call("probe_move", 0, 0, 0, 2*direction, bits(50), 0, 0, 0)
		m = pair.original
		require(m.read(motor.COUNT) == 8 and m.read(motor.HEAD) == m.read(line.TAIL) == head)
		pair.call("probe_move", 0, 0, 0, direction, bits(50), 1, 0, 0, limit=5000000)
		require(counts[m] == counts[pair.rewrite] == 26)
		require(pulses(m.events) == (0, 0, 0, 17))
		require(sum(e[0] == "record" for e in m.events) == 9)
		require(m.read(motor.COUNT) == 0 and m.read(motor.HEAD) == (head+1) % 8)
		require(m.read(line.PLANNED+12) == (17*direction) & 0xffffffff)


def short_moves(pair):
	for geom, optimize, target in product((0, 3), (0, 1),
			((0, 0, 12, 4), (0, 0, -21, -6), (0, 0, 0, 9), (24, -12, 5, 13), (-17, 8, 24, 0))):
		install(pair, geom)
		m = pair.original
		pair.call("probe_move", *target, bits(30), 0, 0, optimize)
		move = motor.slot(m.read(line.TAIL)-1)
		if geom == 3:
			segments = m.read(move+0x68, 1)
			expected = [sum(m.read(move+0x74+12*k+2*i, 2) for k in range(segments)) for i in range(3)]
		else:
			expected = [abs(n) for n in target[:3]]
		events = wait(pair)
		require(pulses(events) == (*expected, abs(target[3])), geom, target, pulses(events), expected)
		require(m.read(motor.HEAD) == m.read(line.TAIL))


def thermal_faults(pair):
	for geom, heater, reading in product((0, 3), (heaters.FIRST, heaters.BED), (-11, 25, 300)):
		install(pair, geom)
		pair.write(heater+8, bits(reading))
		pair.write(heaters.ERRORS, 10, 1)
		pair.write(heater+0x48, 0x10, 1)
		pair.write(periodic.DUE, 1, 1)
		pair.call("probe_move", 0, 0, 16, 0, bits(25), 1, 1, 1, limit=5000000)
		m = pair.original
		require(not m.read(periodic.DUE, 1) and m.read(periodic.REPORTS, 1) == 4)
		require(not m.read(motor.COUNT) and any(e[0] == "transfer_poll" for e in m.events))
		fault = reading != 25
		require(bool(m.read(heaters.MOTION, 1) & 4) == fault)
		require((b"Disabling all heaters" in reports.output(m)) == fault)
		if fault:
			require(m.read(heaters.DEBUG, 1) & 8)
			for i, h in enumerate((heaters.FIRST, heaters.BED)):
				require(not m.read(h+12) and not m.read(heaters.DUTY+i, 1))
			# Subsequent relative extrusion must respect the retained debug flag.
			pair.call("probe_move", 0, 0, 0, 20, bits(25), 1, 0, 0)
			require(not m.read(motor.COUNT) and E_HIGH not in m.events)


def contacts(pair):
	for previous, head in product((0, 255), (0, 6, 7)):
		install(pair, head=head, rate=60)
		m = pair.original
		pair.call("probe_move", 160, 0, 0, 0, bits(2), 0, 1, 0, limit=5000000)
		require(m.read(motor.COUNT) == 3)
		pair.call("probe_move", 0, 0, 0, 6, bits(20), 0, 0, 0)
		require(m.read(motor.COUNT) == 4)
		ends.contacts(pair, 3, 63, previous=previous)
		events = wait(pair)
		# The limit abort discards the next two records of the same move.
		records = [e[1][0x69] for e in events if e[0] == "record"]
		require(records == [254, 255], records)
		require(pulses(events)[3] == 6 and m.read(motor.HEAD) == (head+4) % 8)
		if previous:
			require(pulses(events)[:3] == (0, 0, 0))
	for previous, enabled in product((0, 255), (0, 1)):
		install(pair)
		m = pair.original
		pair.call("probe_move", 0, 0, -30, 0, bits(20), 0, 0, 0)
		ends.contacts(pair, 3, 128, previous=previous, enabled=47, probe=enabled, probing=1)
		events = wait(pair)
		expected = (0 if previous else 1) if enabled else 30
		require(pulses(events)[:3] == (expected,)*3, previous, enabled, pulses(events))
		require(m.read(ends.HIT) == (30-expected if enabled else 0xffffffff))


def arcs(pair):
	for geom, g, cold, long_way in product((0, 3), (2, 3), (0, 1), (0, 1)):
		counts = install(pair, geom, head=6, rate=30, steps=(16, 16, 16, 32))
		m = pair.original
		pair.write(probe.TOOL+0x38, bits(20 if cold else 205))
		pair.write(periodic.DUE, 1, 1)
		y = 2 if (g == 2) != long_way else -2
		arc.command(pair, g, 0x158, 3, 2, y, 0, 0.5, 1200, 2, 0, 0)
		pair.call("arc_move", arc.COMMAND, limit=16000000)
		events = list(m.events)
		events.extend(wait(pair))
		require(m.read(line.PLANNED, 16) == int.from_bytes(pack("<4i", 32, y*16, 0, 16), "little"))
		require(pulses(events)[3] == (0 if cold else 16), geom, g, cold, long_way, pulses(events))
		require(counts[m] == counts[pair.rewrite] and m.read(line.TAIL) == m.read(motor.HEAD))
		require(not m.read(periodic.DUE, 1) and m.read(periodic.REPORTS, 1) == 4)
		require(any(e[0] == "transfer_poll" for e in events))
		if long_way:
			require(any(e[0] == "irq" and e[2] == 8 for e in events))


def dual_timer(pair):
	# Schedule one TIM4 update per TIM2 interrupt. This tests interaction,
	# not elapsed hardware time. A control cycle starts on sample 64.
	for bad in (False, True):
		counts = install(pair, sample=True)
		pair.write(heaters.DERIVED+0x14, 2, 1)
		pair.write(heaters.FIRST+1, 1, 1)
		pair.write(heaters.BED+1, 1, 1)
		pair.write(heaters.ERRORS, 10, 1)
		pair.write(pwm.TICKS, 326)
		sample = 0 if bad else 3900
		pair.write(pwm.SAMPLES, pack("<4H", sample, 13, 3800, 27))
		pair.call("probe_move", 0, 0, 0, 300, bits(5), 1, 0, 0, limit=12000000)
		m = pair.original
		require(counts[m] == 301 and pulses(m.events) == (0, 0, 0, 300))
		require(m.read(pwm.COUNT) == 301 % 64 and m.read(pwm.TICKS) == 301-64)
		require(m.read(pwm.FILTERED, 2) == sample and m.read(pwm.FILTERED+2, 2) == 3800)
		require(m.read(periodic.REPORTS, 1) == 4 and not m.read(periodic.DUE, 1))
		for channel, (port, mask) in enumerate(pwm.PORTS[:2]):
			duty = 0 if bad else 237
			require(m.read(heaters.DUTY+channel, 1) == m.read(pwm.LATCH+channel, 1) == duty)
			writes = [e for e in m.events if e[0] == "write" and e[1] in (port, port+4) and e[3] == mask]
			require(writes[-1] == ("write", port+(4 if bad else 0), 4, mask))
		require((b"Disabling all heaters" in reports.output(m)) == bad)


def verify(pair):
	with pair.intercept(*SERVICES):
		backpressure(pair)
		short_moves(pair)
		thermal_faults(pair)
		dual_timer(pair)
		contacts(pair)
		arcs(pair)
