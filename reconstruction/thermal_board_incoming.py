"""Check pending serial input and M112 during and after a blocking heater wait."""
from contextlib import ExitStack
from pathlib import Path
from struct import pack

from unicorn import UC_HOOK_CODE

from machine import require
from receiver import PENDING, SLOT
from terminal import hooks
from uart import USART3
import thermal_control_test as h
import thermal_linked_motion_test as link
import thermal_periodic_test as periodic
import thermal_pwm_test as pwm
from thermal_board_pid import Record
from thermal_motion_services_test import QUEUE
from thermal_startup_motion_test import SYSTICK, TIM4, IRQS, HOT, ROOM, WARM
from thermal_targets_test import bits

REFERENCE = Path(__file__).with_name("thermal_board_incoming.tsv")
INCOMING = b"M112\nM105\nG1 E1 F600\n"
UNKNOWN = b"Unknown command:M112 \r\n"


def enqueue(unit, payload):
	for byte in payload:
		unit.m.write(USART3, 0xa0, 2)
		unit.m.write(USART3+4, byte, 2)
		unit.interrupt("usart3_irq")
	unit.m.write(USART3, 0x80, 2)


def queued(m):
	return (m.read(QUEUE+96)-m.read(QUEUE+100)) % 96


def timers(unit, hot, bed):
	m = unit.m
	m.write(pwm.SAMPLES, pack("<4H", hot, 13, bed, 27))
	stop = unit.clock.count[TIM4]+390
	while not m.read(periodic.DUE, 1):
		require(unit.clock.count[TIM4] < stop)
		base = unit.clock.first()
		if base != SYSTICK:
			m.write(base+16, 1, 2)
		unit.interrupt(IRQS[base])
		unit.clock.advance(m, base)
	require(m.read(h.TICK) == 500+unit.clock.now//72000)


class Wait:
	def __init__(self, unit, command, handles):
		self.unit = unit
		self.command = command
		self.steps = 0
		self.trailing = 0
		self.notifications = []
		for name, callback in (("touch_map", self.touch), ("m112_notify", self.notify)):
			at = unit.entries["q5_"+name]
			handles.append(unit.u.hook_add(UC_HOOK_CODE, callback, None, at, at))
		unit.u.ctl_flush_tb()

	def touch(self, cpu, pc, size, data):
		# The real touch handler still executes. Separate the regular
		# scheduling point from the two polls after each control cycle.
		m = self.unit.m
		if not m.read(PENDING, 1) or m.read(SLOT+6, 2) != self.command:
			return
		if self.trailing:
			self.trailing -= 1
			return
		if m.read(periodic.COUNT, 1):
			return
		i = self.steps
		require(i < 11 and not self.notifications)
		if not i:
			require(not queued(m))
			enqueue(self.unit, INCOMING)
		require(queued(m) == len(INCOMING))
		self.steps += 1
		self.trailing = 2
		timers(self.unit, 744 if i < 2 or self.command == 190 else HOT, ROOM if i < 4 else WARM)

	def notify(self, cpu, pc, size, data):
		m = self.unit.m
		self.notifications.append(m.read(h.TICK))
		m.events.append(("m112_notify", m.read(h.TICK), m.read(h.DUTY, 2)))


def foreground(trial, name, line=b"", advance=False):
	for unit in trial.boards:
		unit.m.events.clear()
		if line:
			enqueue(unit, line)
		unit.respond()
		unit.run_to_poll(unit.resume)
		if advance:
			unit.advance()
	trial.commands += 1
	return trial.check(name)


def receive_while_waiting(trial, command):
	m = trial.m
	tool = command == 109
	line = b"M109 S200\n" if tool else b"M190 S60\n"
	power = 0xff00 if tool else 0xff
	when = 1872 if tool else 1186
	require(not trial.control(ROOM, ROOM))
	if tool:
		require(trial.send("M140 S65") == b"TargetBed:65\r\n")
	else:
		require(trial.send("M104 S200") == b"TargetExtr0:200\r\n")

	with ExitStack() as stack:
		waits = [Wait(unit, command, stack.enter_context(hooks(unit.m))) for unit in trial.boards]
		out = foreground(trial, line.decode().strip()+" with RX", line)
		require(out.startswith(line+b"ok 0\r\n") and INCOMING in out)
		require(b"Unknown command" not in out and out.count(b"ok 0") == 1)
		require(all(w.steps == (11 if tool else 5) and not w.trailing and not w.notifications for w in waits))
		require(m.read(h.TICK) == when and queued(m) == len(INCOMING) and not m.read(PENDING, 1))
		require(m.read(h.DUTY, 2) == power)
		require(foreground(trial, "M112") == b"ok 0\r\n"+UNKNOWN)
		require(all(w.notifications == [when] for w in waits))
		require(queued(m) == len(INCOMING)-5 and m.read(h.DUTY, 2) == power)
		require(m.read(h.FIRST+12) == bits(200) and m.read(h.BED+12) == bits(65 if tool else 60))
		require(not m.read(link.motor.COUNT) and not m.read(h.MOTION, 1) & 4)
		expect = b"199.76 /200 B:60.04 /65 B@:255 @:0" if tool else b"170.00 /200 B:60.04 /60 B@:0 @:255"
		require(foreground(trial, "M105") == b"ok 0\r\nT:"+expect+b"\r\n")
		require(queued(m) == len(INCOMING)-10)
		require(foreground(trial, "G1 E1 F600", advance=True) == b"ok 0\r\n")
		require(not queued(m) and trial.pulses() == (0, 0, 0, 90))
		require(m.read(h.DUTY, 2) == m.read(pwm.LATCH, 2) == power)

	# Repeat a plain M112 with both temporary code hooks removed.
	require(not trial.control(744, WARM))
	before = m.read(h.DUTY, 2)
	require(before == (0xffff if tool else 255))
	require(trial.send("M112") == UNKNOWN)
	require(m.read(h.DUTY, 2) == before)
	require(m.read(h.FIRST+12) == bits(200) and m.read(h.BED+12) == bits(65 if tool else 60))
	require(trial.send("M105").endswith(b"@:255\r\n"))


def verify(sections, entries, raw=None, offsets=None, update=False):
	record = Record(sections, entries, raw, offsets)
	for command in (109, 190):
		receive_while_waiting(record.start(0 if command == 109 else 1, "wait"), command)
	return record.finish(REFERENCE, update)


def self_test(sections, entries):
	return verify(sections, entries)
