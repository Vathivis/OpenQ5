"""Exercise the OpenQ5 active-file policy from reset through a scheduled lift."""
from unicorn import arm_const as arm

from board_link import TIM2, link
from machine import REGS, require
from sd_blocks import LOCKS, VOLUME
from sd_board_complete import foreground
from sd_board_resume import FAN
from sd_board_swap import card
from sd_files import FILE
from sd_position import ACTIVE
from sd_provider_paths import ServiceBoard
from sd_reopen import STATUS
from stop_test import FATAL as MESSAGE, FLAGS, HEATERS
from storage_replies import FATAL
from thermal_board_test import ROOM, ThermalBoard
from thermal_pwm_test import DUTY, LATCH, PORTS
from thermal_targets_test import bits

ERROR = b"fatal:Testing fatal error"
OFF = b"T:25.00 /0 B:25.00 /0 B@:0 @:0\r\n"


def temperatures(m, tool, bed, duty):
	require(m.read(HEATERS[0]+12) == bits(tool) and m.read(HEATERS[2]+12) == bits(bed))
	require(m.read(DUTY, 2) == duty)


class FatalPrint(ServiceBoard):
	raised = False
	closed = False

	def stop(self, u, pc, width, stage):
		if u.reg_read(REGS[0]) == FATAL:
			m = self.m
			require(u.reg_read(REGS[1]) == FILE and m.string(m.read(MESSAGE)) == b"Testing fatal error")
			require(not self.raised and m.read(FILE+ACTIVE, 1) and m.read(FILE) == m.read(LOCKS) == VOLUME)
			temperatures(m, 190, 55, 0xffff)
			self.raised = True
			return
		super().stop(u, pc, width, stage)

	def closing(self, u, pc, width, unused):
		if self.raised and u.reg_read(REGS[0]) == FILE:
			# The target clear must precede any attempt to sync or close.
			temperatures(self.m, 0, 0, 0)
			require(not self.closed and not self.m.read(FILE+ACTIVE, 1))
			self.closed = True

	def wait(self, u, pc, width, unused):
		if self.m.read(link.motor.COUNT):
			u.emu_stop()

	def lift(self):
		# Let the foreground enqueue the real lift. Run the timer schedule
		# at the wait entry, then execute that entry with the emptied queue.
		self.m.events.clear()
		self.respond()
		self.paused = False
		self.u.emu_start(self.resume, 0, count=3500000)
		pc = self.u.reg_read(arm.UC_ARM_REG_PC)
		require(pc == self.entries["q5_wait_motion"] and self.raised and self.closed)
		require(self.m.read(link.motor.COUNT) and self.visits["q5_relative_move"] == 1)
		count = self.clock.count[TIM2]
		self.advance()
		require(self.clock.count[TIM2] > count and not self.m.read(link.motor.COUNT))
		self.run_to_poll(pc | 1)
		return self.clock.count[TIM2]-count


def verify(sections, entries):
	volume = card(b"M106 S45\nM999 S1\nM106 S67\n")
	b = FatalPrint(sections, entries, bytes(2048), False)
	b.attach(volume, 2, volume.blocks, False)
	b.request = False
	b.at(entries["q5_file_close"], b.closing)
	b.at(entries["q5_wait_motion"], b.wait)
	b.start(0x5c)
	b.check()
	m = b.m
	b.send(b"M104 S190\n")
	b.send(b"M140 S55\n")
	for _ in range(3):
		ThermalBoard.elapsed(b, ROOM, ROOM)
	temperatures(m, 190, 55, 0xffff)
	require(m.read(LATCH, 2) == 0xffff)
	for port, mask in PORTS[:2]:
		require(("write", port, 4, mask) in m.events)
	b.send(b"M32 PRINT.GCO\n")
	foreground([b], "fan before fatal error")
	require(m.read(FAN, 1) == 45)
	ticks = b.lift()
	temperatures(m, 0, 0, 0)
	require(not m.read(LATCH, 2) and b.visits["q5_stop_machine"] == 1 and m.read(FLAGS, 1) & 1)
	for port, mask in PORTS[:2]:
		require(("write", port+4, 4, mask) in m.events and ("write", port, 4, mask) not in m.events)
	require(b.uart[-1].startswith(OFF+ERROR))
	require(not m.read(FILE) and not m.read(LOCKS) and not m.read(STATUS, 1))
	count = b.visits["q5_dispatch_command"]
	foreground([b], "after abort")
	b.send(b"M105\n")
	require(ERROR in b.uart[-1] and b.visits["q5_dispatch_command"] == count and m.read(FAN, 1) == 45)
	b.send(b"M999\n")
	require(not m.read(MESSAGE) and b"Continue from fatal state" in b.uart[-1])
	b.send(b"M105\n")
	require(b.uart[-1].endswith(OFF))
	b.send(b"M114\n")
	require(b"Z:10.000" in b.uart[-1] and m.read(FAN, 1) == 45 and not m.read(FILE+ACTIVE, 1))
	b.check()
	return dict(starts=1, lift_mm=10, timer2=ticks)
