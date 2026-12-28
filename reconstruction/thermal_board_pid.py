"""Check PID calibration, restart, factory defaults and reload from the reset vector."""
from collections import Counter
from pathlib import Path
from struct import pack

from machine import difference, require
import thermal_control_test as h
import thermal_periodic_test as periodic
import thermal_pwm_test as pwm
from thermal_board_test import Trial, machines
from thermal_pid_restart_test import DWELLS, READINGS, HEATERS
from thermal_startup_motion_test import ROOM, TIM4

REFERENCE = Path(__file__).with_name("thermal_board_pid.tsv")
GAINS = (
	("218 2.8233", "222 0.7527", "226 2.6475"),
	("108 3.561", "112 1.582", "116 2.004"),
)


class Record:
	def __init__(self, sections, entries, raw, offsets):
		self.arguments = sections, entries, raw, offsets
		self.rows = ["Heater\tBoot\tInput\tState and events (SHA-256)"]
		self.trials = []

	def start(self, channel, label, image=bytes(2048), fill=0x5a):
		boards = machines(*self.arguments, image, True, fill)
		trial = Trial(boards, self.rows, f"{channel}\t{label}")
		self.trials.append(trial)
		return trial

	def finish(self, reference, update):
		if update:
			require(self.arguments[2] is not None, "A stock comparison is required")
			reference.write_text("\n".join(self.rows)+"\n", encoding="utf-8", newline="\n")
		else:
			saved = reference.read_text(encoding="utf-8").splitlines()
			require(self.rows == saved, "Thermal states changed", difference(saved, self.rows))
		interrupts, visits = Counter(), Counter()
		for trial in self.trials:
			interrupts.update(trial.unit.interrupts)
			visits.update(trial.unit.visits)
		return dict(starts=len(self.trials), commands=sum(t.commands for t in self.trials),
			states=len(self.rows)-1, interrupts=interrupts, visits=visits)


def schedule(unit, channel):
	# A scheduling point before the real UI event function. The handler
	# still runs. As in 48's short run, supply the time and one complete
	# PWM period per change in the synthetic temperature.
	observed = []

	def tick(u, pc, size, data):
		m = unit.m
		if m.read(h.TUNE, 1) == 255:
			return
		index = len(observed)
		require(index < 12 and m.read(h.TUNE, 1) == channel)
		observed.append(m.read(h.DUTY+channel, 1))
		hot, bed = READINGS[index%2]
		m.write(pwm.SAMPLES, pack("<4H", hot, 13, bed, 27))
		m.write(h.TICK, m.read(h.TICK)+DWELLS[channel][index%2])
		for _ in range(256):
			m.write(TIM4+16, 1, 2)
			unit.interrupt("tim4_irq")
		require(m.read(pwm.LATCH+channel, 1) == observed[-1])

	unit.at(unit.entries["q5_poll_ui_event"], tick)
	unit.u.ctl_flush_tb()
	return observed


def coefficients(trial, channel):
	heater = HEATERS[channel]
	return bytes(trial.m.cpu.mem_read(heater+0x1c, 12))


def report(trial, channel):
	out = trial.send("M205")
	for value in GAINS[channel]:
		require(b"EPR:3 "+value.encode()+b" " in out)
	return out


def tune(trial, channel):
	require(not trial.control(ROOM, ROOM))
	traces = [schedule(unit, channel) for unit in trial.boards]
	before = trial.unit.calls["nv_write"]
	out = trial.send(f"M303 S{60 if channel else 200} P{channel} R5 X1")
	require(out.startswith(b"Info:PID Autotune start\r\n"))
	require(b"PID Autotune finished" in out and out.count(b" Classic PID") == 3)
	require(all(trace == [255, 0, 254, 0, 170, 0, 114, 0, 78, 0, 54, 0] for trace in traces))
	require(trial.unit.calls["nv_write"] == before+68)
	m = trial.m
	require(m.read(h.TUNE, 1) == 255 and not m.read(h.DUTY, 2))
	# The normal main loop handles the pending control request before
	# the next external print poll.
	require(not m.read(periodic.DUE, 1) and m.read(pwm.TICKS) == 342)
	require(m.read(h.TICK) == (27626 if channel else 45626))
	require(trial.send("M105") == b"T:194.59 /0 B:55.71 /0 B@:0 @:0\r\n")
	report(trial, channel)
	image = bytes(trial.unit.eeprom)
	offset = 106 if channel else 216
	gains = coefficients(trial, channel)
	require(image[offset] == 1 and image[offset+2:offset+14] == gains)
	require(image[104] == (sum(image[:1100])-image[104]) & 255)
	return image, gains


def reload(trial, channel, image, gains):
	m = trial.m
	heater = HEATERS[channel]
	require(not trial.unit.calls["nv_write"] and m.read(heater+3, 1) == 1)
	require(coefficients(trial, channel) == gains)
	saved = report(trial, channel)
	require(b"SelectExtruder:0" in trial.send("M502"))
	require(m.read(heater+3, 1) == (0 if channel else 3))
	require(coefficients(trial, channel) != gains)
	# M205 reads the stored settings even while M502 has placed the
	# factory coefficients and control mode in the active records.
	require(report(trial, channel) == saved)
	require(b"Configuration loaded from EEPROM" in trial.send("M501"))
	require(m.read(heater+3, 1) == 1 and coefficients(trial, channel) == gains)
	require(report(trial, channel) == saved)
	require(image == trial.unit.eeprom)
	require(trial.send("M104 S200") == b"TargetExtr0:200\r\n")
	require(trial.send("M140 S60") == b"TargetBed:60\r\n")
	duties = []
	for hot, bed in [READINGS[1], (436, 3428), READINGS[0], READINGS[1], READINGS[1]]:
		require(not trial.control(hot, bed))
		duties.append(m.read(h.DUTY+channel, 1))
	require(duties == ([0, 0, 0, 95, 125] if channel else [0, 0, 0, 55, 101]))
	power = b"B@:125 @:0" if channel else b"B@:255 @:101"
	require(trial.send("M105") == b"T:194.59 /200 B:55.71 /60 "+power+b"\r\n")


def verify(sections, entries, raw=None, offsets=None, update=False):
	record = Record(sections, entries, raw, offsets)
	for channel in (0, 1):
		image, gains = tune(record.start(channel, "tune"), channel)
		reload(record.start(channel, "reload", image, 0xff), channel, image, gains)
	return record.finish(REFERENCE, update)


def self_test(sections, entries):
	return verify(sections, entries)
