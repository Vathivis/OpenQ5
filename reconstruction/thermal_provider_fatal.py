"""Check the replacement fatal-print service with no Z lift and active PWM."""
from contextlib import ExitStack
from struct import unpack_from

from card_job_test import ControlPanel, Services, card, foreground, running, send
from machine import REGS, require
from sd_blocks import LOCKS, VOLUME
from sd_files import FILE
from sd_position import ACTIVE, CURRENT, OFFSET, RECORD
from sd_reopen import STATUS
from storage_replies import FATAL
from thermal_board_test import IRQS, ROOM, SYSTICK, TIM4, ThermalBoard, bits, h, link, pwm

MESSAGE = 0x200024b8
HEIGHT = 0x20001f18+0x1a4
MOTOR = 0x20002024
TRIGGER = b"M999 S1\n"
JOB = TRIGGER+b"M104 S230\nG1 Z1 F90\n"
REPLY = (b"fatal:Testing fatal error Printer stopped and heaters disabled due to this error. "
	b"Fix error and restart with M999.\r\n")
COLD = b"T:25.00 /0 B:25.00 /0 B@:0 @:0\r\n"
ACTIVE_HEAT = (bits(200), bits(65), 0xffff)
CLEARED = (0, 0, 0)
SAVED = b"P:0|T0:200.00|B:65.00|FanSp:0|h:0|m:0|Z:0.50|F:10.00|C:0|"


def heater_state(m):
	return m.read(h.FIRST+12), m.read(h.BED+12), m.read(h.DUTY, 2)


class NoLift(Services):
	def stop(self, u, pc, width, stage):
		if u.reg_read(REGS[0]) == FATAL:
			# Observe the real call through openq5_resume. Do not supply
			# a return code, edit the machine or skip the service.
			require(u.reg_read(REGS[1]) == FILE and self.steps == [])
			m = self.m
			require(m.string(m.read(MESSAGE)) == b"Testing fatal error")
			require(m.read(FILE+OFFSET) == len(TRIGGER))
			require(m.read(FILE+ACTIVE, 1) == m.read(STATUS, 1) == 1)
			require(m.read(FILE) == m.read(LOCKS) == VOLUME)
			require(heater_state(m) == ACTIVE_HEAT)
			self.before_abort = len(m.events)
			self.on_entry = dict(self.disk.blocks)
			self.transfers = len(self.disk.transfers)
			self.steps.append("fatal")
			return
		super().stop(u, pc, width, stage)

	def observe(self, u, pc, width, name):
		if not self.steps:
			return
		m = self.m
		self.steps.append(name)
		if name == "clear_heater_targets":
			require(heater_state(m) == ACTIVE_HEAT and m.read(FILE+ACTIVE, 1))
			return
		require(heater_state(m) == CLEARED)
		require(not m.read(FILE+ACTIVE, 1) and not m.read(STATUS, 1))
		if name == "file_close":
			require(u.reg_read(REGS[0]) == FILE and m.read(FILE) == m.read(LOCKS) == VOLUME)
			# The original motor stop may follow a long wait. Both
			# outputs must already be low at the first FAT operation.
			require(not m.read(pwm.LATCH, 2))
			outputs = [e for e in m.events[self.before_abort:] if e[0] == "write" and
				any(e[1] in (port, port+4) and e[3] & bit for port, bit in pwm.PORTS[:2])]
			require(outputs == [("write", port+4, 4, bit) for port, bit in pwm.PORTS[:2]], outputs)
		else:
			require(not m.read(FILE) and not m.read(LOCKS))
		if name == "stop_machine":
			require(u.reg_read(REGS[0]) == 1)

	def watch(self):
		self.steps = []
		for name in ("clear_heater_targets", "file_close", "wait_motion", "stop_machine", "relative_move"):
			self.at(self.entries["q5_"+name], self.observe, name)
		self.u.ctl_flush_tb()


def check_pwm(b, phase):
	# The service has already cleared the outputs. The next phase-zero
	# interrupt repeats both low writes. No intervening pulse is valid.
	m = b.m
	require(m.read(pwm.PHASE, 2) == phase*0x101)
	off = [("write", port+4, 4, bit) for port, bit in pwm.PORTS[:2]]
	ports = {address+offset for address, _ in pwm.PORTS[:2] for offset in (0, 4)}
	start = b.clock.count[TIM4]
	due = 257-phase
	while b.clock.count[TIM4]-start <= due:
		base = b.clock.first()
		if base != SYSTICK:
			m.write(base+16, 1, 2)
		m.events.clear()
		b.interrupt(IRQS[base])
		b.clock.advance(m, base)
		ticks = b.clock.count[TIM4]-start
		if base != TIM4:
			continue
		actual = [e for e in m.events if e[0] == "write" and e[1] in ports]
		require(actual == (off if ticks == due else []), ticks, actual)
		require(not m.read(pwm.LATCH, 2))
	require(heater_state(m) == CLEARED)
	ThermalBoard.elapsed(b, ROOM, ROOM)
	require(not m.read(pwm.LATCH, 2) and heater_state(m) == CLEARED)
	# Other pins on these ports are active during foreground work.
	require(not any(e[0] == "write" and e[1] == port and e[3] & bit
		for port, bit in pwm.PORTS[:2] for e in m.events))
	return due


def recovery(b, vol, moved):
	# A change of Z creates a power-fail file before dispatch. The
	# OpenQ5 abort and subsequent commands must leave that file alone.
	require(b.disk.blocks == b.on_entry and not b.disk.transfers[b.transfers:])
	writes = [sector for write, sector, _, _ in b.disk.transfers if write]
	if not moved:
		require(not writes and b.on_entry == vol.blocks)
		return
	entry = b.on_entry[vol.root][64:96]
	cluster, length = unpack_from("<HI", entry, 26)
	require(entry[:11] == b"MKS_PFT SYS" and length == 100)
	sector = vol.data+(cluster-2)*vol.size
	require(b.on_entry[sector] == SAVED.ljust(512, b"\0"))
	require(b.on_entry[vol.first] == b.on_entry[vol.first+vol.width])
	expected = [vol.root, sector, vol.first, vol.first+vol.width, vol.root]
	if vol.fat == 3:
		expected.append(vol.base+1)
	require(writes == expected, writes, expected)


def check(sections, entries, panel, clusters, ceiling, moved, intervals):
	with ExitStack() as stack:
		vol = card(JOB, clusters=clusters)
		b = NoLift(sections, entries, bytes(2048), False)
		b.connect(stack, panel, vol, vol.blocks, False)
		b.start(0x5c)
		b.check()
		boards = [b]
		m = b.m
		send(boards, b"M114\n")
		# Use the actual settings and move paths to get both sides of
		# the motor latch, without injecting any motion or heater fields.
		send(boards, f"M206 T3 P153 X{ceiling}\n".encode())
		if moved:
			send(boards, b"G1 Z0.5 F600\n")
		z = bits(0.5 if moved else 0)
		require(m.read(HEIGHT) == bits(ceiling) and not m.read(HEIGHT+4) and m.read(CURRENT+8) == z)
		require(bool(m.read(MOTOR, 1) & 1) == (not moved))
		send(boards, b"M104 S200\n")
		send(boards, b"M140 S65\n")
		for _ in range(intervals):
			ThermalBoard.elapsed(b, ROOM, ROOM)
		require(m.read(pwm.LATCH, 2) == 0xffff)
		send(boards, b"M105\n")
		require(b.uart[-1] == b"M105\nok 0\r\nT:25.00 /200 B:25.00 /65 B@:255 @:255\r\n")
		send(boards, b"M23 PRINT.GCO\n")
		send(boards, b"M24\n")
		running(boards, 1, 1, 1)
		b.watch()
		require(b.disk.blocks == vol.blocks)
		before = b.visits.copy()
		record = bytes(b.u.mem_read(RECORD, 72))
		phase = m.read(pwm.PHASE, 1)
		foreground(boards, "file fatal")
		require(b.steps == ["fatal", "clear_heater_targets", "file_close", "wait_motion", "stop_machine"])
		b.steps.clear()
		require(b.visits["q5_relative_move"] == before["q5_relative_move"])
		require(b.visits["q5_dispatch_m"] == before["q5_dispatch_m"]+1)
		require(b.uart[-1] == (COLD if moved else b"")+REPLY, b.uart[-1])
		require(link.pulses(m.events) == (0, 0, 0, 0) and m.read(CURRENT+8) == z)
		require(m.read(MOTOR, 1) & 1 and not m.read(pwm.LATCH, 2))
		require(not m.read(FILE) and not m.read(LOCKS) and m.read(FILE+OFFSET) == len(TRIGGER))
		require(b.u.mem_read(RECORD, 72) == record)
		running(boards, 0, 0, 0)
		foreground(boards, "after fatal")
		require(b.visits["q5_dispatch_m"] == before["q5_dispatch_m"]+1)
		send(boards, b"M105\n")
		require(b.uart[-1] == b"M105\n"+REPLY+b"ok 0\r\n")
		send(boards, b"M999\n")
		require(not m.read(MESSAGE) and b.uart[-1] == b"M999\nok 0\r\ninfo:Continue from fatal state\r\n")
		send(boards, b"M105\n")
		require(b.uart[-1] == b"M105\nok 0\r\n"+COLD)
		recheck = check_pwm(b, phase)
		send(boards, b"M105\n")
		require(b.uart[-1] == b"M105\nok 0\r\n"+COLD)
		require(m.read(CURRENT+8) == z and m.read(FILE+OFFSET) == len(TRIGGER))
		running(boards, 0, 0, 0)
		recovery(b, vol, moved)
		require(not b.masked)
		b.check()
		return phase, recheck


def verify(sections, entries, directory=None):
	panel = ControlPanel(sections, entries)
	# Exact equality and strictly above the lift threshold, with and
	# without a prior move. Each pair uses a distinct PWM phase.
	results = []
	for clusters in (1024, 5000, 70000):
		for ceiling, moved, intervals in ((15, False, 2), (14.5, False, 3), (15.5, True, 2), (15, True, 3)):
			results.append(check(sections, entries, panel, clusters, ceiling, moved, intervals))
	return dict(starts=len(results), cleared_before_close=len(results), phase_zero=sorted(set(results)))
