"""Check idle shutdown, motor-only stop, PWM and retained usage on the board."""
from pathlib import Path
from struct import pack

from machine import require
import thermal_control_test as h
import thermal_pwm_test as pwm
from thermal_board_pid import Record
from thermal_startup_motion_test import SYSTICK, TIM4, IRQS, WARM
from thermal_targets_test import bits

REFERENCE = Path(__file__).with_name("thermal_board_idle.tsv")
STAMP = 0x20000cc4
IDLE_TIMEOUT = 0x20000cc8
MOTOR_TIMEOUT = 0x20000ccc
FILAMENT = 0x200020e8
REPORT = b"Printed filament:0.01m Printing time:0 days 0 hours 0 min\r\n"
POWERED = b"T:170.00 /200 B:60.04 /65 B@:255 @:255\r\n"
REQUESTED_OFF = b"T:170.00 /0 B:60.04 /0 B@:255 @:255\r\n"
LOW = (("write", 0x40011014, 4, 8), ("write", 0x40010814, 4, 1))


def advance_to(trial, source, target):
	# A foreground pass at the requested deadline. Counters exclude
	# the 500 startup ticks while waiting for the wireless device.
	for unit in trial.boards:
		m = unit.m
		m.events.clear()
		while unit.clock.count[source] < target:
			base = unit.clock.first()
			if base != SYSTICK:
				m.write(base+16, 1, 2)
			unit.interrupt(IRQS[base])
			unit.clock.advance(m, base)
		require(m.read(h.TICK) == unit.clock.count[SYSTICK]+500)
		unit.respond()
		unit.run_to_poll(unit.resume)
	return trial.check(f"{IRQS[source]} {target}")


def move(trial, full):
	m = trial.m
	require(not trial.control(744, WARM) and m.read(h.FIRST+8) == bits(170))
	require(trial.send("M104 S200") == b"TargetExtr0:200\r\n")
	require(trial.send("M140 S65") == b"TargetBed:65\r\n")
	require(not trial.send("M85 S1" if full else "M84 S1"))
	require(m.read(IDLE_TIMEOUT) == (1000 if full else 0))
	require(m.read(MOTOR_TIMEOUT) == (360000 if full else 1000))
	require(not trial.send("G1 E5 F1200") and trial.pulses() == (0, 0, 0, 450))
	require(m.read(FILAMENT) == bits(5) and m.read(STAMP) == 614)
	for _ in range(8):
		require(not trial.control(744, WARM))
	require(m.read(h.TICK) == 1529 and m.read(h.DUTY, 2) == m.read(pwm.LATCH, 2) == 0xffff)
	for elapsed in (999, 1000):
		require(not advance_to(trial, SYSTICK, 114+elapsed))
		require(m.read(h.TICK) == 614+elapsed and not m.read(h.MOTION, 1) & 1)
		require(m.read(h.FIRST+12) == bits(200) and m.read(h.BED+12) == bits(65))


def disable_writes(m):
	return [e for e in m.events if e[0] == "write" and e[1] in (0x40011810, 0x40010c10)]


def stop(trial, full):
	m = trial.m
	count = trial.unit.calls["nv_write"]
	released = [("write", 0x40011810, 4, bit) for bit in (16, 2)]
	released += [("write", 0x40010c10, 4, bit) for bit in (256, 8)]
	out = advance_to(trial, SYSTICK, 1115)
	require(m.read(h.TICK) == 1615 and m.read(STAMP) == 614)
	if full:
		require(out == b"wait\r\nTargetExtr0:0\r\n"+REPORT+b"TargetBed:0\r\n"+REQUESTED_OFF)
		require(disable_writes(m) == released and m.read(h.MOTION+1, 1) & 8)
		require([e[1] for e in m.events if e[0] == "nv_write"] == [125, 129, 104])
		require(not trial.send("M84") and not disable_writes(m))
	else:
		require(out == b"wait\r\n" and not disable_writes(m))
		require(not m.read(h.MOTION, 1) & 1 and not m.read(h.MOTION+1, 1) & 8)
		require(trial.send("M84") == POWERED and disable_writes(m) == released)
		require(m.read(h.FIRST+12) == bits(200) and m.read(h.BED+12) == bits(65))
		require(trial.unit.calls["nv_write"] == count)
		require(trial.send("M104 S0") == b"TargetExtr0:0\r\n"+REPORT)
		require(trial.send("M140 S0") == b"TargetBed:0\r\n")
	require(m.read(h.MOTION, 1) & 1 and m.read(h.MOTION+2, 1) & 4)
	require(not m.read(h.FIRST+12) and not m.read(h.BED+12))
	require(m.read(h.DUTY, 2) == m.read(pwm.LATCH, 2) == 0xffff)
	require(m.read(pwm.PHASE+1, 1) == 219)
	require(trial.unit.calls["nv_write"] == count+3)
	require(trial.unit.eeprom[125:133] == pack("<If", 1, 0.005))

	# Clearing the targets, clearing the duties and driving the output
	# pins low are three separate events in this schedule.
	require(not trial.control(744, WARM))
	require(m.read(h.TICK) == 1643 and not m.read(h.DUTY, 2))
	require(m.read(pwm.PHASE+1, 1) == 60 and m.read(pwm.LATCH, 2) == 0xffff)
	require(not advance_to(trial, TIM4, 4096))
	require(m.read(h.TICK) == 1700 and m.read(pwm.LATCH, 2) == 0xffff)
	require(not any(e in LOW for e in m.events))
	require(not advance_to(trial, TIM4, 4097))
	require(m.read(h.TICK) == 1701 and not m.read(pwm.LATCH, 2))
	require(tuple(e for e in m.events if e in LOW) == LOW)
	require(trial.send("M105") == b"T:170.00 /0 B:60.04 /0 B@:0 @:0\r\n")
	require(REPORT in trial.send("M115"))
	require(trial.unit.calls["nv_write"] == count+3)
	return bytes(trial.unit.eeprom)


def verify(sections, entries, raw=None, offsets=None, update=False):
	record = Record(sections, entries, raw, offsets)
	for name, full in (("M85", True), ("M84", False)):
		trial = record.start(name, "move")
		move(trial, full)
		image = stop(trial, full)
		restart = record.start(name, "restart", image, 0xff)
		require(not restart.unit.calls["nv_write"] and restart.unit.eeprom == image)
		require(not restart.m.read(FILAMENT))
		require(b"Printed filament:0.00m" in restart.send("M115"))
	return record.finish(REFERENCE, update)


def self_test(sections, entries):
	return verify(sections, entries)
