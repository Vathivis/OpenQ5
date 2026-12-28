"""Run preheat and cool via the touch controller while PWM and ADC are active."""
from contextlib import contextmanager
from pathlib import Path

import display_targets_board as d
from machine import require
from thermal_board_display_interrupt import FAULT, GOOD, FaultRecord, run_timers
from thermal_board_eeprom import DeviceTrial, ThermalDevices
from thermal_board_profile import check_profile, profile, settings
from thermal_board_test import TIM4, bits, h, periodic, pwm

REFERENCE = Path(__file__).with_name("thermal_board_preset.tsv")
PREHEAT = b"TargetExtr0:210\r\nTargetBed:50\r\n"
COOL = b"TargetExtr0:0\r\nTargetBed:0\r\nFanspeed:255\r\n"


class PanelTrial(DeviceTrial):
	def tick(self, count, samples=GOOD, label="run"):
		for unit in self.boards:
			m = unit.m
			m.events.clear()
			run_timers(unit, count, samples)
			unit.respond()
			unit.run_to_poll(unit.resume)
			require(not m.read(periodic.DUE, 1))
			require(m.read(pwm.TICKS) == unit.clock.count[TIM4] % 390)
			require(m.read(pwm.COUNT) == unit.clock.count[TIM4] % 64)
		return self.check(f"{label} {count} {samples[0]} {samples[1]}")

	def service(self, samples=GOOD):
		return self.tick(390-self.m.read(pwm.TICKS), samples)

	def tap(self, x, y, page, action=None, samples=GOOD):
		m = self.m
		head = m.read(d.ACTIONS+40, 1)
		require(m.read(d.ACTIONS+41, 1) == head)
		visits = self.unit.visits["q5_ui_action"]
		reply = b""
		for index in range(4):
			for unit in self.boards:
				if index < 3:
					unit.bus.point(x, y)
				else:
					unit.bus.release()
			label = f"press {x} {y}" if index < 3 else "release"
			reply += self.tick(78, samples, label)
		delta = int(action is not None)
		require(m.read(d.PAGE, 1) == page)
		require(self.unit.visits["q5_ui_action"] == visits+delta)
		require(m.read(d.ACTIONS+40, 2) == (head+delta)%20*257)
		if delta:
			require(m.read(d.ACTIONS+2*head, 2) == action)
		return reply

	def targets(self, tool, bed):
		require(self.m.read(d.TOOL) == bits(tool) and self.m.read(d.BED) == bits(bed))

	def power(self, duty, latch):
		require(self.m.read(h.DUTY, 2) == duty and self.m.read(pwm.LATCH, 2) == latch)

	def report(self, hot, bed, tool_target, bed_target, duty):
		self.targets(tool_target, bed_target)
		require(self.m.read(h.DUTY, 2) == duty)
		line = f"T:{hot} /{tool_target} B:{bed} /{bed_target} B@:{duty>>8} @:{duty&255}\r\n"
		result = self.send("M105")
		require(result == line.encode(), result, line)


@contextmanager
def panel(record, image, icons, label, channel=0, orientation=0xee):
	with d.interactive(*record.arguments, icons, d.FORMATS, orientation, image=image) as boards:
		for unit in boards:
			ThermalDevices.watch(unit)
		t = PanelTrial(boards, record.rows, f"{channel}\t{label}")
		t.commands = 1  # M115 in the panel fixture
		record.trials.append(t)
		settings(t, image)
		yield t
		require(not t.unit.writes and t.unit.eeprom == image)
	for unit in boards:
		unit.m.events.clear()


def labels(t, tool, bed):
	require(d.caption(t.m, 0x2000ca2e) == b"T1 "+tool)
	require(d.caption(t.m, 0x2000ca30) == b"B "+bed)


def start(t):
	require(not t.tap(30, 125, 32))
	require(t.m.read(h.TICK) == 591)
	labels(t, b"0/180", b"0/50")
	t.report("0.00", "0.00", 0, 0, 0)
	require(t.tap(30, 60, 32, 5006) == PREHEAT)
	require(t.m.read(h.TICK) == 682)
	labels(t, b"25/210", b"25/50")
	t.report("25.00", "25.00", 210, 50, 0)


def normal(t):
	start(t)
	for inputs, hot, bed, duty, latch in (
		(GOOD, "25.00", "25.00", 0xffff, 0),
		((744, 3500), "170.00", "55.71", 255, 0xffff),
		((436, 3500), "199.76", "55.71", 0, 255),
		((364, 3660), "210.18", "46.04", 0xff00, 0),
		((364, 3660), "210.18", "46.04", 0xff00, 0xff00),
		((364, 3660), "210.18", "46.04", 0xff00, 0xff00),
	):
		require(not t.service(inputs))
		t.power(duty, latch)
		t.report(hot, bed, 210, 50, duty)
	labels(t, b"210/210", b"46/50")
	# The release clears the targets and commands the fan. The heater
	# duty changes at the next service and its latch at a PWM boundary.
	require(t.tap(30, 160, 32, 5007, inputs) == COOL)
	require(t.m.read(d.SPEED, 1) == 255 and t.m.read(h.TICK) == 1391)
	t.power(0xff00, 0xff00)
	t.report(hot, bed, 0, 0, 0xff00)
	for index in range(4):
		require(not t.service(inputs))
		t.power(0, 0 if index else 0xff00)
		t.report(hot, bed, 0, 0, 0)
	require(not t.tap(265, 160, 1, samples=inputs))
	require(t.m.read(d.SPEED, 1) == 255)
	t.report(hot, bed, 0, 0, 0)


def after_fault(t, channel):
	start(t)
	m = t.m
	for index in range(10):
		require(t.service(FAULT[channel]) == (b"wait\r\n" if index == 9 else b""))
		require(m.read(h.ERRORS, 1) == index+1 and m.read(h.DEBUG, 1) == 6)
		t.targets(210, 50)
	reply = t.service(FAULT[channel])
	require(b"Disabling all heaters" in reply and b"dry run mode" in reply)
	require(m.read(h.ERRORS, 1) == 10 and m.read(h.DEBUG, 1) == 14)
	t.targets(0, 0)
	t.power(0, 255 if channel else 65535)
	labels(t, b"25/210" if channel else b"-50/210", b"500/50" if channel else b"25/50")
	for cleared in (False, True):
		if cleared:
			require(t.tap(30, 160, 32, 5007) == COOL)
			t.report("25.00", "25.00", 0, 0, 0)
			require(t.send("M999") == b"info:Continue from fatal state\r\n")
		require(t.tap(30, 60, 32, 5006) == PREHEAT)
		t.power(0, 0)
		t.report("25.00" if channel or cleared else "-50.88",
			"500.00" if channel and not cleared else "25.00", 210, 50, 0)
		t.service()
		require(m.read(h.DEBUG, 1) == 14)
		t.power(0, 0)
		t.report("25.00", "25.00", 210, 50, 0)


def verify(sections, entries, raw=None, offsets=None, update=False):
	record = FaultRecord(sections, entries, raw, offsets)
	image = profile(record)
	with panel(record, image, d.PRESET, "preset") as trial:
		normal(trial)
	for channel in (0, 1):
		with panel(record, image, d.PRESET, "fault", channel) as trial:
			after_fault(trial, channel)
	return record.finish(REFERENCE, update)


def self_test(sections, entries):
	return verify(sections, entries)
