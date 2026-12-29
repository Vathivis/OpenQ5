"""Regression tests for the linked Start, Pause, Progress and Fatal services."""
from contextlib import ExitStack
from itertools import product

import unicorn as uc

from card_job_test import running, start
from dispatch_m_test import SLOT, command
from display_dispatch_test import FLAGS
from display_print_test import PRINT
from machine import Machine, require
import reports
from sd_blocks import LOCKS, VOLUME, VOLUMES, header
from sd_board_complete import foreground
from sd_board_job import CURSOR, HISTORY, ControlPanel, card
from sd_board_mount import send
from sd_files import FILE, POSITION, descriptor
from sd_position import ACTIVE, MOUNTED, OFFSET, RECORD
from sd_reopen import STATUS
import stop_test as stop
import thermal_control_test as h
import thermal_pwm_test as pwm
import uart

REGISTERS = list(range(13))
FAILURE = b"Error:SD request failed\r\n"


def controls(sections, entries):
	with ExitStack() as stack:
		boards = start(stack, sections, entries, ControlPanel(sections, entries), card(b"M105\nM105\n"))
		b, = boards
		m = b.m
		send(boards, b"M23 PRINT.GCO\n")
		send(boards, b"M24\n")
		running(boards, 1, 1, 1)
		require(m.read(CURSOR) == HISTORY)
		foreground(boards, "one temperature report")
		for _ in range(2):
			send(boards, b"M25\n")
			running(boards, 0, 2, 0)
			foreground(boards, "paused")
			require(m.read(POSITION) == m.read(FILE+OFFSET) == 5)
		send(boards, b"M27\n")
		require(b.uart[-1].endswith(b"SD printing byte 5/10\r\n"))
		send(boards, b"M24\n")
		running(boards, 1, 1, 1)
		require(m.read(POSITION) == m.read(FILE+OFFSET) == 5)
		send(boards, b"M22\n")
		send(boards, b"M24\n")
		running(boards, 0, 0, 0)
		require(b.uart[-1].endswith(FAILURE) and not m.read(FILE) and not m.read(LOCKS))
		b.check()


def reader(sections):
	m = Machine(sections, {})
	uart.configure(m)
	m.write(VOLUMES+4, VOLUME)
	m.write(VOLUME, header(3, size=1))
	m.write(FILE, descriptor(100, position=5))
	m.write(LOCKS, VOLUME)
	m.write(LOCKS+10, 1, 2)
	m.write(FILE+MOUNTED, 1, 1)
	return m


def refused(sections, entries):
	for address, value, width in ((FILE+4, 42, 2), (LOCKS, 0, 4), (FLAGS, 4, 1)):
		m = reader(sections)
		m.write(address, value, width)
		m.write(CURSOR, HISTORY+12)
		command(m, 24)
		m.run(entries["q5_dispatch_m"], (SLOT,), REGISTERS, 0, 200000, 0)
		require(reports.output(m) == FAILURE and not m.read(FILE+ACTIVE, 1) and not m.read(PRINT+5, 1))
		require(m.read(CURSOR) == HISTORY+12 and m.read(FLAGS, 1) == (4 if address == FLAGS else 0))


def fatal(sections, entries, tools, bed, stale):
	m = reader(sections)
	m.write(FILE+ACTIVE, 1, 1)
	m.write(STATUS, 1, 1)
	m.write(PRINT+5, 1, 1)
	m.write(FLAGS, 0x87, 1)
	m.write(RECORD, 0xa8, 1)
	if stale:
		m.write(FILE+4, 42, 2)
	# Suppress the optional lift and a repeated motor-only stop.
	m.write(stop.MOTION+0x1a4, h.f(15))
	m.write(stop.FLAGS, 1, 1)
	m.write(stop.MESSAGE, b"reader\0")
	m.write(h.CONFIG+0x74, bytes([tools, bed]))
	for name in ("q5_derive_config", "q5_assign_adc_channels", "q5_init_heater_channels"):
		m.run(entries[name], (), REGISTERS, 0, 200000, 0)
	require(m.read(h.DERIVED+0x31, 1) == tools+2)
	heaters = [m.read(h.TABLE+4*i) for i in range(tools+bed)]
	for heater in heaters:
		m.write(heater+12, h.f(60))
	# Both arrays include the inactive slots and actual fan channel.
	initial = b"\xff\x37\x80\x3c\x69"
	m.write(h.DUTY, initial)
	m.write(pwm.LATCH, initial)
	latched = bytearray(initial)
	latched[0] = 0
	if bed:
		latched[tools] = 0
	closed = []

	def before_close(cpu, pc, width, data):
		require(not any(m.read(heater+12) for heater in heaters))
		require(m.cpu.mem_read(h.DUTY, 5) == bytes(tools+bed)+initial[tools+bed:])
		require(m.cpu.mem_read(pwm.LATCH, 5) == latched)
		require([e for e in m.events if e[0] == "write"] ==
			[("write", port+4, 4, bit) for port, bit in pwm.PORTS[:1+bed]])
		closed.append(pc)

	close = entries["q5_file_close"]
	m.cpu.hook_add(uc.UC_HOOK_CODE, before_close, None, close, close)
	m.run(entries["q5_fatal_stop"], (stop.MESSAGE,), REGISTERS, 0, 800000, 0)
	require(closed == [close] and m.read(stop.FATAL) == stop.MESSAGE and m.read(RECORD, 1) == 0xa8)
	require(m.read(FILE) == m.read(LOCKS) == (VOLUME if stale else 0))
	require(not m.read(FILE+ACTIVE, 1) and not m.read(STATUS, 1) and not m.read(PRINT+5, 1))
	require(m.read(FLAGS, 1) == 0x80 and reports.output(m).startswith((FAILURE if stale else b"")+b"fatal:reader "))


def verify(sections, entries):
	controls(sections, entries)
	refused(sections, entries)
	for tools, bed, stale in product((1, 2), (0, 1), (False, True)):
		fatal(sections, entries, tools, bed, stale)
	return 12
