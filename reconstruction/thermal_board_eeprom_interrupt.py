"""Check TIM4 and USART3 delivery inside a settings byte transfer."""
from pathlib import Path

from machine import REGS, require
from settings import MIRROR
from thermal_board_display_interrupt import FAULT, FaultRecord, h, pwm, run_timers, start_fault, unchanged
from thermal_board_gains import FACTORY, MODES, UPDATED
from thermal_board_incoming import enqueue, foreground, queued

REFERENCE = Path(__file__).with_name("thermal_board_eeprom_interrupt.tsv")


def schedule(unit, channel, readback, ticks):
	address = MODES[channel]+6
	unit.transfers = unit.injections = 0

	def advance(b):
		b.transfers += 1
		chip, m = b.chip, b.m
		# The model's nack stage begins on the repeated-start read
		# request and lasts through the last input bit.
		if chip.stage != ("nack" if readback else "data") or chip.address != address:
			return
		b.injections += 1
		require(b.injections == 1 and not queued(m))
		require(len(b.writes) == (83 if channel else 192)+4*readback)
		require(not b.u.reg_read(REGS[0]))
		expected = UPDATED if readback else FACTORY[channel]
		require(chip.image[address:address+4] == expected[4:8])
		require(m.cpu.mem_read(MIRROR+address, 4) == expected[4:8])
		require(chip.incoming == ([0]*8 if readback else []))
		before = (chip.stage, chip.address, chip.clock, chip.data, bytes(chip.incoming))
		enqueue(b, b"M105\n")
		run_timers(b, ticks, FAULT[channel])
		require(before == (chip.stage, chip.address, chip.clock, chip.data, bytes(chip.incoming)))
		require(queued(m) == 5)
		unchanged(m, channel)

	unit.before("nv_receive_byte" if readback else "nv_send_byte", advance)


def store(trial, channel, readback, ticks):
	m = trial.m
	require(not trial.send(f"M204 S{channel} X10.125 Y2.5 Z24.75"))
	start_fault(trial, channel, 10)
	for unit in trial.boards:
		schedule(unit, channel, readback, ticks)

	response = foreground(trial, "M500 and incoming M105", b"M500\n")
	prefix = b"M500\nok 0\r\nM105\nInfo:Configuration stored to EEPROM.\r\n"
	require(response.startswith(prefix) and queued(m) == 5)
	require(m.read(h.TICK) == 1757)
	for unit in trial.boards:
		require(unit.transfers == (212 if readback else 1326) and unit.injections == 1)
		require(unit.chip.access.total() == 4550 and len(unit.writes) == 230)
		nv = unit.eeprom
		require(nv[104] == (128 if channel else 56) == (sum(nv[:1100])-nv[104]) & 255)
		require(nv[MODES[channel]+2:MODES[channel]+14] == UPDATED)
		require(unit.u.mem_read(MIRROR, 2048) == nv)

	active = (b"T:25.00 /200 B:500.00 /65 B@:0 @:255\r\n" if channel
		else b"T:-50.88 /200 B:25.00 /65 B@:255 @:255\r\n")
	stopped = (b"T:25.00 /0 B:500.00 /0 B@:0 @:0\r\n" if channel
		else b"T:-50.88 /0 B:25.00 /0 B@:0 @:0\r\n")
	pending = foreground(trial, "pending M105")
	require(not queued(m))
	if ticks == 389:
		require(response == prefix and pending == b"ok 0\r\n"+active)
		unchanged(m, channel)
		response = trial.control(*FAULT[channel])
	else:
		require(pending == b"ok 0\r\n"+stopped)
	require(b"dry run mode" in response and b"Disabling all heaters" in response)
	require(m.read(h.DEBUG, 1) == 14 and not m.read(h.DUTY, 2))
	require(m.read(pwm.LATCH, 2) == (255 if channel else 65535))
	require(not trial.control(*FAULT[channel]))
	require(not m.read(pwm.LATCH, 2) and trial.send("M105") == stopped)


def verify(sections, entries, raw=None, offsets=None, update=False):
	record = FaultRecord(sections, entries, raw, offsets)
	for channel in (0, 1):
		for readback in (False, True):
			ticks = 389 if readback != bool(channel) else 390
			label = "read" if readback else "write"
			with record.connected(channel, f"{label} {ticks}") as trial:
				store(trial, channel, readback, ticks)
	return record.finish(REFERENCE, update)


def self_test(sections, entries):
	return verify(sections, entries)
