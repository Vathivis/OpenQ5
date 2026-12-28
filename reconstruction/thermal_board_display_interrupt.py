"""Check pending heater requests while an LCD repaint is in progress."""
from pathlib import Path
from struct import pack

from unicorn.arm_const import UC_ARM_REG_PRIMASK

from display_bus import DATA
from machine import FLASH, REGS, require
from thermal_board_eeprom import DeviceRecord, ROOM, TIM4, h, periodic, pwm
from thermal_board_incoming import timers
from thermal_board_test import IRQS, SYSTICK, bits

REFERENCE = Path(__file__).with_name("thermal_board_display_interrupt.tsv")
GOOD = (ROOM, ROOM)
FAULT = ((4092, ROOM), (ROOM, 0))
STATUS = FLASH+0x71628


class FaultRecord(DeviceRecord):
	def __init__(self, sections, entries, raw, offsets):
		super().__init__(sections, entries, raw, offsets)
		# Supply a distinct synthetic label at each of the six status
		# addresses used by the home screen after a heater shutdown.
		self.resources.data.update({STATUS+i*12: f"W{i+1}\0".encode() for i in range(6)})


def run_timers(unit, count, samples):
	# A complete interval can pass while the previous request is still
	# pending. Do not clear the flag or call any foreground routine here.
	m = unit.m
	require(not unit.u.reg_read(UC_ARM_REG_PRIMASK))
	m.write(pwm.SAMPLES, pack("<4H", samples[0], 13, samples[1], 27))
	stop = unit.clock.count[TIM4]+count
	while unit.clock.count[TIM4] < stop:
		base = unit.clock.first()
		if base != SYSTICK:
			m.write(base+16, 1, 2)
		unit.interrupt(IRQS[base])
		unit.clock.advance(m, base)
	require(m.read(h.TICK) == 500+unit.clock.now//72000)


def start_fault(trial, channel, intervals):
	require(trial.send("M104 S200") == b"TargetExtr0:200\r\n")
	require(trial.send("M140 S65") == b"TargetBed:65\r\n")
	for index in range(intervals):
		# The serial receiver issues its idle notice after 1000 ms.
		require(trial.control(*FAULT[channel]) == (b"wait\r\n" if index == 8 else b""))
		require(trial.m.read(h.ERRORS, 1) == index+1 and trial.m.read(h.DEBUG, 1) == 6)


def unchanged(m, channel):
	power = 255 if channel else 65535
	require(m.read(h.ERRORS, 1) == 10 and m.read(h.DEBUG, 1) == 6)
	require(m.read(h.FIRST+12) == bits(200) and m.read(h.BED+12) == bits(65))
	require(m.read(h.DUTY, 2) == m.read(pwm.LATCH, 2) == power)


def pixels(unit):
	return sum(e[:2] == ("write", DATA) for e in unit.m.events)


def delayed_refresh(trial, channel, inputs):
	# During the tenth heater pass the home screen draws two fan labels.
	# Stop just before drawing the first number, after clearing its field.
	def draw(unit):
		unit.draws += 1
		label = unit.u.reg_read(REGS[0])
		if STATUS <= label < STATUS+72:
			unit.notices.append(label)
		if unit.draws != 2:
			return
		require(pixels(unit) == 603 and not unit.m.read(periodic.DUE, 1))
		for count, samples in inputs:
			run_timers(unit, count, samples)
			require(pixels(unit) == 603)
			unchanged(unit.m, channel)
			require(unit.m.read(pwm.FILTERED+channel*2, 2) == samples[channel])

	for unit in trial.boards:
		unit.draws = 0
		unit.notices = []
		unit.before("draw_text_at", draw)
		unit.m.events.clear()
		timers(unit, *FAULT[channel])
		unit.respond()
		unit.run_to_poll(unit.resume)
		require(unit.draws == 6 and pixels(unit) > 603)
	require(not trial.check("tenth service with LCD interrupts"))
	unchanged(trial.m, channel)
	require(trial.m.read(periodic.DUE, 1) == (inputs[0][0] == 390))


def check_pending(trial, channel, inputs):
	m = trial.m
	active = (b"T:25.00 /200 B:500.00 /65 B@:0 @:255\r\n" if channel
		else b"T:-50.88 /200 B:25.00 /65 B@:255 @:255\r\n")
	stopped = (b"T:25.00 /0 B:500.00 /0 B@:0 @:0\r\n" if channel
		else b"T:-50.88 /0 B:25.00 /0 B@:0 @:0\r\n")
	response = trial.send("M105")
	require(response.startswith(active))
	if inputs[0][0] == 389:
		require(response == active and not m.read(periodic.DUE, 1))
		unchanged(m, channel)
		response = trial.control(*FAULT[channel])
		require(trial.unit.clock.count[TIM4] == 4290)
	if inputs[-1][1] == GOOD:
		# Two timer requests merged. Only the latest filtered value is
		# consumed, so the error count decreases once, from ten to nine.
		require(response == active and m.read(h.ERRORS, 1) == 9)
		require(m.read(h.DEBUG, 1) == 6 and m.read(h.DUTY, 2) == 65535)
		require(trial.send("M105") == b"T:25.00 /200 B:25.00 /65 B@:255 @:255\r\n")
		require(not trial.control(*GOOD) and m.read(h.ERRORS, 1) == 8)
		require(m.read(pwm.LATCH, 2) == 65535)
		require(all(not unit.notices for unit in trial.boards))
	else:
		require(b"Disabling all heaters" in response and b"dry run mode" in response)
		require(m.read(h.DEBUG, 1) == 14 and not m.read(h.DUTY, 2))
		require(not m.read(h.FIRST+12) and not m.read(h.BED+12))
		require(m.read(pwm.LATCH, 2) == (255 if channel else 65535))
		require(trial.send("M105") == stopped)
		require(not trial.control(*FAULT[channel]) and not m.read(pwm.LATCH, 2))
		require(all(unit.notices == [STATUS+12*channel]*3 for unit in trial.boards))


def verify(sections, entries, raw=None, offsets=None, update=False):
	record = FaultRecord(sections, entries, raw, offsets)
	for channel in (0, 1):
		bad = FAULT[channel]
		for label, inputs in (
				("early", [(389, bad)]), ("due", [(390, bad)]),
				("recover", [(390, bad), (390, GOOD)]), ("relapse", [(390, GOOD), (390, bad)])):
			with record.connected(channel, label) as trial:
				start_fault(trial, channel, 9)
				delayed_refresh(trial, channel, inputs)
				check_pending(trial, channel, inputs)
	return record.finish(REFERENCE, update)


def self_test(sections, entries):
	return verify(sections, entries)
