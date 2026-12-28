"""Check the real reset and main loop with timer events at print polls."""
from collections import Counter
from pathlib import Path
from struct import pack

import board_link as board
from machine import FLASH, difference, require
import thermal_control_test as h
import thermal_linked_motion_test as link
import thermal_periodic_test as periodic
import thermal_pwm_test as pwm
from thermal_startup_motion_test import SYSTICK, TIM4, IRQS, ROOM, WARM, HOT
from thermal_targets_test import bits

REFERENCE = Path(__file__).with_name("thermal_board_reference.tsv")


class ThermalBoard(board.Board):
	def elapsed(self, hot, bed):
		# The foreground is parked at the external print poll. Drive
		# interrupts to the next service request without touching globals.
		m = self.m
		m.events.clear()
		m.write(pwm.SAMPLES, pack("<4H", hot, 13, bed, 27))
		last = self.clock.count[TIM4]+390
		while not m.read(periodic.DUE, 1):
			require(self.clock.count[TIM4] < last, "Missing control request")
			base = self.clock.first()
			if base != SYSTICK:
				m.write(base+16, 1, 2)
			self.interrupt(IRQS[base])
			self.clock.advance(m, base)
		require(m.read(h.TICK) == 500+self.clock.now//72000)
		require(m.read(pwm.COUNT) == self.clock.count[TIM4] % 64)
		self.respond()
		self.run_to_poll(self.resume)
		require(not m.read(periodic.DUE, 1))


def machines(sections, entries, raw, offsets, image, delta, fill):
	boards = [ThermalBoard(sections, entries, image, delta)]
	if raw is not None:
		stock = {key: FLASH+offset for key, offset in offsets.items()}
		boards.insert(0, ThermalBoard(None, stock, image, delta, raw))
	for unit in boards:
		unit.start(fill)
	board.compare(boards, "startup")
	return boards


class Trial:
	def __init__(self, boards, rows, label):
		self.boards = boards
		self.rows = rows
		self.label = label
		self.unit = boards[-1]
		self.m = self.unit.m
		self.commands = 0
		self.check("reset")

	def check(self, action):
		board.compare(self.boards, action)
		self.rows.append(f"{self.label}\t{action}\t{board.fingerprint(self.boards[0])}")
		return self.unit.uart[-1]

	def send(self, command):
		line = command.encode()+b"\n"
		for unit in self.boards:
			unit.send(line)
		reply = self.check(command)
		self.commands += 1
		prefix = line+b"ok 0\r\n"
		require(reply.startswith(prefix), command, reply)
		return reply[len(prefix):]

	def control(self, hot, bed):
		for unit in self.boards:
			unit.elapsed(hot, bed)
		return self.check(f"service {hot} {bed}")

	def pulses(self):
		return link.pulses(self.m.events)


def heated_moves(trial, delta):
	m = trial.m
	require(m.read(h.DEBUG, 1) == 6 and not m.read(h.ERRORS, 1))
	require(trial.send("M104 S200") == b"TargetExtr0:200\r\n")
	require(trial.send("M140 S65") == b"TargetBed:65\r\n")
	require(not trial.send("M203 S1"))
	require(not trial.control(ROOM, ROOM))
	require(m.read(h.FIRST+8) == m.read(h.BED+8) == bits(25) and m.read(h.DUTY, 2) == 0xffff)

	require(not trial.send("G1 X1 Y2 E1 F600"))
	require(trial.pulses() == ((466, 37, 488, 0) if delta else (79, 157, 0, 0)))
	require(m.read(link.line.PLANNED+12) == 90 and m.read(periodic.DUE, 1))
	# The queued move finished with a pending service. The first
	# foreground pass uses the already filtered room-temperature sample.
	require(not trial.control(744, WARM))
	require(m.read(h.FIRST+8) == bits(25))
	require(not trial.control(744, WARM))
	require(trial.send("M105") == b"T:170.00 /200 B:60.04 /65 B@:255 @:255\r\n")
	require(not trial.send("G1 X1.1 Y2.1 E2 F600"))
	require(trial.pulses() == ((34, 8, 25, 90) if delta else (8, 8, 0, 90)))
	require(m.read(link.line.PLANNED+12) == 180)
	require(not trial.control(HOT, WARM))
	require(trial.send("M114") == b"X:1.10 Y:2.10 Z:0.000 E:2.0000\r\n")
	expected = b"T:199.76 /200 B:60.04 /65 B@:255 @:0\r\n"
	require(trial.control(HOT, WARM) == expected)
	require(trial.send("M105") == expected and m.read(h.TICK) == 1071)


def shutdown(trial, bed):
	m = trial.m
	readings = (HOT, 0) if bed else (4092, WARM)
	for i in range(10):
		out = trial.control(*readings)
		require((b"T:" in out) == (i in (4, 9)))
		require(m.read(h.DEBUG, 1) == 6 and m.read(h.ERRORS, 1) == i+1)
		require(m.read(h.DUTY, 2) == (0 if bed else 0xffff))
	out = trial.control(*readings)
	require(b"Disabling all heaters" in out and b"dry run mode" in out)
	require(m.read(h.TICK) == 2329 and m.read(h.DEBUG, 1) == 14)
	require(not m.read(h.DUTY, 2) and not m.read(h.FIRST+12) and not m.read(h.BED+12))
	require(m.read((h.BED if bed else h.FIRST)+0x48, 1) & 8)
	report = b"T:199.76 /0 B:500.00" if bed else b"T:-50.88 /0 B:60.04"
	require(trial.send("M105") == report+b" /0 B@:0 @:0\r\n")
	require(not trial.send("G1 E4 F600") and trial.pulses() == (0, 0, 0, 0))
	require(trial.send("M114") == b"X:1.10 Y:2.10 Z:0.000 E:2.0000\r\n")
	require(b"marked defect" in trial.send("M104 S170"))
	require(trial.send("M999") == b"info:Continue from fatal state\r\n")
	out = trial.send("M104 S180")
	require(b"dry run mode" in out and b"marked defect" not in out)
	require(not m.read(h.FIRST+12) and not m.read(h.DUTY, 2))
	# Flush the old PWM latch without changing the fault flag.
	require(not trial.control(ROOM, ROOM))
	require(not m.read(pwm.LATCH, 2) and m.read(h.DEBUG, 1) == 14 and m.read(h.ERRORS, 1) == 9)


def verify(sections, entries, raw=None, offsets=None, update=False):
	require(not update or raw is not None)
	rows = ["Geometry\tBoot\tInput\tState and events (SHA-256)"]
	commands = 0
	interrupts, visits = Counter(), Counter()
	for delta in (False, True):
		name = "delta" if delta else "cartesian"
		image = bytes(2048)
		for stage, fill in (("blank", 0x5a), ("restart", 0xff)):
			boards = machines(sections, entries, raw, offsets, image, delta, fill)
			trial = Trial(boards, rows, f"{name}\t{stage}")
			previous = bytes(trial.unit.eeprom)
			if stage == "restart":
				require(image == previous and not trial.unit.calls["nv_write"])
			heated_moves(trial, delta)
			shutdown(trial, stage == "blank")
			image = bytes(trial.unit.eeprom)
			require(image == previous)
			commands += trial.commands
			interrupts.update(trial.unit.interrupts)
			visits.update(trial.unit.visits)
	if update:
		REFERENCE.write_text("\n".join(rows)+"\n", encoding="utf-8", newline="\n")
	else:
		saved = REFERENCE.read_text(encoding="utf-8").splitlines()
		require(rows == saved, "Thermal board results changed", difference(saved, rows))
	return dict(starts=4, commands=commands, states=len(rows)-1, interrupts=interrupts, visits=visits)


def self_test(sections, entries):
	return verify(sections, entries)
