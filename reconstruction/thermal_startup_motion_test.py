"""Link initialized serial, heaters, motion commands and the three timer paths."""
from collections import Counter, deque
from struct import pack

from machine import require
from receiver import PENDING, SLOT
import reports
import thermal_control_test as h
import thermal_linked_motion_test as link
import thermal_periodic_test as periodic
import thermal_pwm_test as pwm
import thermal_startup_channels_test as boot
from thermal_linked_waits_test import HOT, ROOM, WARM, TIM4, WATCHDOG
from thermal_motion_services_test import QUEUE, CONSOLE, USART3, interrupt
from thermal_startup_defaults_test import board, timers
from thermal_targets_test import bits

TIM2 = link.timer.TIM2
SYSTICK = 0xe000e010
IRQS = {SYSTICK: "systick_irq", TIM4: "tim4_irq", TIM2: "tim2_irq"}
DELTA = (3, 1, 1, (1, 1, 1), 0)
E = link.line.PLANNED+12


def period(m, base):
	if base == SYSTICK:
		return m.read(base+4)+1
	return (m.read(base+0x28, 2)+1)*(m.read(base+0x2c, 2)+1)


class Clock:
	# Event scheduling model. Use the latest prescaler and reload on
	# the very next interval. No instruction delays or hidden counter state.
	def __init__(self, m):
		self.deadlines = {base: period(m, base) for base in IRQS}
		require(self.deadlines == {SYSTICK: 72000, TIM4: 21109, TIM2: 36000})
		self.now = 0
		self.count = Counter()
		self.incoming = deque()
		self.shutdown = None

	def first(self):
		return min(self.deadlines, key=self.deadlines.get)

	def advance(self, m, base):
		self.now = self.deadlines[base]
		self.deadlines[base] += period(m, base)
		self.count[base] += 1

	def check(self, m):
		require(m.read(h.TICK) == self.count[SYSTICK])
		require(m.read(pwm.TICKS) == self.count[TIM4] % 390)
		require(m.read(pwm.COUNT) == self.count[TIM4] % 64)
		require(m.read(pwm.PHASE+1, 1) == self.count[TIM4] % 256)


class Sequence:
	def __init__(self, pair, image, profile=None):
		self.pair = pair
		self.m = m = pair.original
		self.image = board(pair, image, profile=profile)
		timers(pair)
		require(m.read(CONSOLE+16) == QUEUE and m.read(USART3+12, 2) & 32)
		require(not m.read(QUEUE+96, 8) and not m.read(PENDING, 1))
		require(m.read(link.motor.INTERVAL) == 5000 and m.read(link.motor.REPEAT) == 1)
		require(m.read(h.CONFIG+0x60) == bits(150))
		self.clocks = {device: Clock(device) for device in pair.machines}
		self.clock = self.clocks[m]

	def sample(self, hot, bed):
		self.pair.write(pwm.SAMPLES, pack("<4H", hot, 13, bed, 27))

	def sync(self):
		other = self.clocks[self.pair.rewrite]
		require(vars(other) == vars(self.clock))
		self.clock.check(self.m)
		require(self.m.read(h.TICK) == self.clock.now//72000)

	def cycle(self, hot, bed):
		# Advance both idle machines to the next control request.
		m, pair = self.m, self.pair
		require(not m.read(link.motor.COUNT))
		self.sample(hot, bed)
		while not m.read(periodic.DUE, 1):
			base = self.clock.first()
			if base != SYSTICK:
				pair.write(base+16, 1, 2)
			pair.call(IRQS[base])
			for device, clock in self.clocks.items():
				clock.advance(device, base)
		self.sync()
		pair.call("idle_service", limit=3000000)
		require(not m.read(periodic.DUE, 1))
		return reports.output(m)

	def pump(self, m, *_):
		# One foreground poll corresponds to one TIM2 deadline. Execute
		# intervening SysTick, TIM4 and optional serial interrupts in place.
		clock = self.clocks[m]
		if not m.read(link.motor.COUNT):
			return 1
		if clock.shutdown is None and m.read(h.DEBUG, 1) & 8:
			clock.shutdown = (clock.count[TIM4], m.events.count(link.E_HIGH), m.read(h.DUTY, 2))
			m.events.append(("shutdown", *clock.shutdown))
		require(clock.count[TIM2] < 20000, "Queue did not drain")
		if clock.incoming:
			m.feed(USART3, [0, 0, 0, 32])
			m.feed(USART3+4, [clock.incoming.popleft()])
			interrupt(self.pair, m, "q5_usart3_irq")
			require(not m.inputs.pop(USART3) and not m.inputs.pop(USART3+4))
			m.write(USART3, 0x80, 2)
		while True:
			base = clock.first()
			key = "q5_"+IRQS[base]
			if base == SYSTICK:
				interrupt(self.pair, m, key)
			else:
				link.timer_interrupt(self.pair, m, key, base)
			clock.advance(m, base)
			if base == TIM2:
				return 1

	def receive(self, data):
		pair, m = self.pair, self.m
		require(not m.read(PENDING, 1))
		if data:
			for byte in data+b"\n":
				pair.feed(USART3, [0, 0, 0, 32])
				pair.feed(USART3+4, [byte])
				pair.call("usart3_irq")
				pair.write(USART3, 0x80, 2)
		pair.call("receive_commands", limit=2000000)
		require(reports.output(m) == b"ok 0\r\n" and m.read(PENDING, 1) == 1)
		require(m.read(QUEUE+96) == m.read(QUEUE+100))
		require(pair.call("peek_command", results=1) == SLOT)

	def dispatch(self, data=None, incoming=b""):
		pair, m = self.pair, self.m
		self.receive(data)
		head = m.read(QUEUE+100)
		if data == b"M400":
			for clock in self.clocks.values():
				clock.incoming.extend(incoming)
			with pair.intercept("gui_pump"):
				pair.mock("gui_pump", self.pump)
				pair.call("dispatch_command", SLOT, limit=20000000)
			self.sync()
			require(not self.clock.incoming and not m.read(link.motor.COUNT))
			require(not m.read(link.motor.ACTIVE, 1) and not m.read(link.motor.MOVE))
			require(m.read(QUEUE+96) == (head+len(incoming)) % 96 and m.read(QUEUE+100) == head)
		else:
			pair.call("dispatch_command", SLOT, limit=5000000)
		self.events = list(m.events)
		out = reports.output(m)
		pair.call("finish_command", SLOT)
		require(not m.read(PENDING, 1))
		return out


def heat(seq):
	require(seq.dispatch(b"M104 S200") == b"TargetExtr0:200\r\n")
	require(seq.dispatch(b"M140 S65") == b"TargetBed:65\r\n")
	require(not seq.dispatch(b"M203 S1"))
	require(seq.m.read(h.FIRST+12) == bits(200) and seq.m.read(h.BED+12) == bits(65))


def motion(seq, command, sample, expected_e, pulses, ticks):
	m = seq.m
	require(not seq.dispatch(command) and m.read(E) == expected_e)
	seq.sample(*sample)
	before = seq.clock.count[TIM2]
	out = seq.dispatch(b"M400", b"M105\n")
	require(seq.events.count(WATCHDOG) == ticks and seq.clock.count[TIM2] == before+ticks)
	require(link.pulses(seq.events) == pulses and m.read(E) == expected_e)
	require(m.read(QUEUE+100) == (m.read(QUEUE+96)-5) % 96)
	return out, seq.dispatch()


def temperature_changes(pair, profile):
	seq = Sequence(pair, bytes(2048), profile)
	m = seq.m
	heat(seq)
	require(not seq.cycle(ROOM, ROOM))
	require(m.read(h.FIRST+8) == bits(25) and m.read(h.DUTY, 2) == 0xffff)

	# The cold absolute E still advances the logical position. A warm
	# reading during the move does not retroactively restore the E steps.
	report = b"T:170.00 /200 B:60.04 /65 B@:255 @:255\r\n"
	pulses = (466, 37, 488, 0) if profile else (79, 157, 0, 0)
	require(motion(seq, b"G1 X1 Y2 E1 F600", (744, WARM), 90, pulses, 515 if profile else 162) == (b"", report))
	require(m.read(h.FIRST+8) == bits(170) and m.read(h.DUTY, 2) == 0xffff)
	require(not seq.cycle(744, WARM))

	pulses = (34, 8, 25, 90) if profile else (8, 8, 0, 90)
	require(motion(seq, b"G1 X1.1 Y2.1 E2 F600", (HOT, WARM), 180, pulses, 95) == (b"", report))
	require(not seq.cycle(HOT, WARM) and m.read(h.DUTY, 2) == 0xff00)
	report = b"T:199.76 /200 B:60.04 /65 B@:255 @:0\r\n"
	require(motion(seq, b"G1 E3 F600", (ROOM, ROOM), 270, (0, 0, 0, 90), 91) == (b"", report))
	require(seq.cycle(ROOM, ROOM) == b"T:25.00 /200 B:25.00 /65 B@:255 @:255\r\n")
	require(m.read(h.TICK) == 571 and m.read(h.DUTY, 2) == 0xffff)
	require(m.read(QUEUE+96) == m.read(QUEUE+100) == 10)
	return seq.image


def fault(pair, image):
	seq = Sequence(pair, image, DELTA)
	require(seq.image == image)
	m = seq.m
	heat(seq)
	for i in range(10):
		out = seq.cycle(744, 0)
		require((b"B:500.00" in out) == (i in (4, 9)))
		require(m.read(h.ERRORS, 1) == i+1 and m.read(h.DUTY, 2) == 255 and m.read(h.DEBUG, 1) == 6)

	# The eleventh bad reading occurs inside M400. Dry run suppresses
	# the next G1. It does not discard the remainder of the current move.
	out, report = motion(seq, b"G1 E4 F600", (744, 0), 360, (0, 0, 0, 360), 365)
	require(b"heated bed: temp sensor defect" in out and b"Disabling all heaters" in out)
	require(report == b"T:170.00 /0 B:500.00 /0 B@:0 @:0\r\n")
	require(seq.clock.shutdown == (4291, 112, 0), seq.clock.shutdown)
	require(m.read(h.DEBUG, 1) == 14 and not m.read(h.DUTY, 2) and not m.read(pwm.LATCH, 2))
	require(not m.read(h.FIRST+12) and not m.read(h.BED+12))
	require(not seq.dispatch(b"G1 E6 F600") and m.read(E) == 360 and not m.read(link.motor.COUNT))
	require(b"dry run mode" in seq.dispatch(b"M104 S170") and not m.read(h.FIRST+12))
	require(not seq.cycle(744, WARM))
	require(seq.dispatch(b"M999") == b"info:Continue from fatal state\r\n")
	require(m.read(h.DEBUG, 1) == 14 and not m.read(h.DUTY, 2))
	require(seq.dispatch(b"M105") == b"T:170.00 /0 B:60.04 /0 B@:0 @:0\r\n")

	# A fresh restart from the same EEPROM clears the volatile dry run.
	restarted = Sequence(pair, seq.image, DELTA)
	require(restarted.image == image and m.read(h.DEBUG, 1) == 6 and not m.read(h.ERRORS, 1))
	require(restarted.dispatch(b"M104 S170") == b"TargetExtr0:170\r\n")


def verify(pair):
	with pair.intercept(*boot.SERVICES):
		temperature_changes(pair, None)
		fault(pair, temperature_changes(pair, DELTA))
