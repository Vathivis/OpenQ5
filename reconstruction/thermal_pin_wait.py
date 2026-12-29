"""Check the real periodic shutdown inside the M226 input wait."""
from pathlib import Path

import unicorn as uc
from unicorn import arm_const as arm

from machine import FLASH, REGS, difference, require
from thermal_board_display_interrupt import FAULT
from thermal_board_incoming import PENDING, SLOT, queued, timers
from thermal_board_test import TIM4, bits, board, h, machines, periodic, pwm
from thermal_pin_commands import INPUT, READ
from thermal_sensor_gaps import observe_unmapped

REFERENCE = Path(__file__).with_name("thermal_pin_wait.tsv")
NEXT = b"M105\n"
CHANNELS = (
	b"T:-50.88 /0 B:25.00 /0 B@:0 @:0\r\n",
	b"T:25.00 /0 B:500.00 /0 B@:0 @:0\r\n",
)


class Poll:
	def __init__(self, unit, pin):
		self.unit = unit
		self.pin = pin
		self.at = unit.entries["q5_pin_read"]
		self.skip = False
		self.simulated = 0
		self.line = f"M226 P{pin} S1\n".encode()+NEXT
		unit.m.write(INPUT, 0)
		unit.queue_serial(self.line)
		unit.respond()
		unit.paused = False
		unit.at(self.at, self.pause)
		unit.u.ctl_flush_tb()

	def pause(self, cpu, pc, width, user):
		if cpu.reg_read(REGS[0]) == self.pin:
			if not self.skip:
				cpu.emu_stop()
			self.skip = False

	def enter(self, channel, step):
		unit = self.unit
		u, m = unit.u, unit.m
		if step:
			# Deliver the next complete control interval at a pin read.
			m.events.clear()
			timers(unit, *FAULT[channel])
			self.skip = True
		with observe_unmapped(u) as hits:
			try:
				u.emu_start((self.at | 1) if step else unit.resume, 0, **unit.limits)
			except uc.UcError as error:
				# This is a conditional continuation. The stock LDR did
				# not complete. Supply only its result, never map address 8.
				require(step and unit.original and self.pin == 89 and hits == [READ])
				require(error.errno == uc.UC_ERR_READ_UNMAPPED)
				require(u.reg_read(arm.UC_ARM_REG_PC) == FLASH+READ[0])
				u.reg_write(REGS[0], (0, 0xffffffff, 0x5a5aa5a5)[step % 3])
				self.simulated += 1
				u.emu_start((FLASH+READ[0]+2) | 1, 0, **unit.limits)
			require(hits == ([READ] if step and unit.original and self.pin == 89 else []))
		require(not unit.paused and u.reg_read(arm.UC_ARM_REG_PC) == self.at)
		require(u.reg_read(REGS[0]) == self.pin and not u.reg_read(arm.UC_ARM_REG_PRIMASK))
		require(queued(m) == len(NEXT) and m.read(PENDING, 1) and m.read(SLOT+6, 2) == 226)
		check(unit, channel, step, self.line)

	def release(self):
		require(self.pin == 88)
		unit = self.unit
		unit.m.events.clear()
		unit.m.write(INPUT, 0x800)
		self.skip = True
		unit.run_to_poll(self.at | 1)
		require(not unit.uart[-1] and queued(unit.m) == len(NEXT) and not unit.m.read(PENDING, 1))
		require(("read", INPUT, 4, 0x800) in unit.m.events)


def check(unit, channel, step, line):
	m = unit.m
	require(unit.clock.count[TIM4] == 390*step and not m.read(periodic.DUE, 1))
	require(m.read(h.ERRORS, 1) == min(step, 10) and m.read(h.DEBUG, 1) == (6 if step < 11 else 14))
	require(m.read(h.FIRST+12) == (bits(200) if step < 11 else 0))
	require(m.read(h.BED+12) == (bits(65) if step < 11 else 0))
	before_trip = 0xff if channel else 0xffff
	require(m.read(h.DUTY, 2) == (before_trip if 1 <= step <= 10 else 0))
	require(m.read(pwm.LATCH, 2) == (before_trip if 2 <= step <= 11 else 0))
	output = board.output(m)
	if step == 11:
		require(b"Disabling all heaters" in output and b"dry run mode" in output)
	elif not step:
		require(output == line+b"ok 0\r\n")
	else:
		require(not output, step, output)
	if step >= 12:
		for port, mask in pwm.PORTS[:2]:
			require(("write", port, 4, mask) not in m.events and ("write", port+4, 4, mask) in m.events)


def verify(sections, entries, raw=None, offsets=None, update=False):
	require(not update or raw is not None)
	rows = ["Pin\tFault channel\tPhase\tGlobal RAM, EEPROM, events and interrupts (SHA-256)"]
	simulated = 0

	for pin in (88, 89):
		for channel in (0, 1):
			units = machines(sections, entries, raw, offsets, bytes(2048), False, 0x5c)

			def record(phase):
				board.compare(units, (pin, channel, phase))
				rows.append(f"{pin}\t{channel}\t{phase}\t{board.fingerprint(units[-1])}")

			for line in (b"M104 S200\n", b"M140 S65\n"):
				for unit in units:
					unit.send(line)
				record(line.decode().strip())
			polls = [Poll(unit, pin) for unit in units]
			for step in range(14):
				for poll in polls:
					poll.enter(channel, step)
				record(step)
			simulated += sum(poll.simulated for poll in polls)
			if pin == 88:
				for poll in polls:
					poll.release()
				record("high")
				for unit in units:
					unit.m.events.clear()
					unit.respond()
					unit.run_to_poll(unit.resume)
					require(unit.uart[-1] == b"ok 0\r\n"+CHANNELS[channel])
					require(not queued(unit.m) and not unit.m.read(h.DUTY, 2))
				record("report")

	require(simulated == (26 if raw is not None else 0))
	if update:
		REFERENCE.write_text("\n".join(rows)+"\n", encoding="utf-8", newline="\n")
	else:
		expected = REFERENCE.read_text(encoding="utf-8").splitlines()
		if rows != expected:
			raise AssertionError("M226 safety trace changed", difference(expected, rows))
	return dict(starts=4, passes=52, released=2, simulated=simulated, states=len(rows)-1)


def self_test(sections, entries):
	return verify(sections, entries)
