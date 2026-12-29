"""Direct calls to four job services on the ordinary, reduced ARM service link."""
from itertools import product

import unicorn as uc

from card_controls_test import reader
from display_dispatch_test import FLAGS
from display_print_test import PRINT
from machine import DATA, SRAM, require
import reports
from sd_blocks import LOCKS, VOLUME
from sd_board_job import CURSOR, HISTORY, LENGTH
from sd_files import FILE, POSITION
from sd_position import ACTIVE, OFFSET, RECORD
from sd_reopen import STATUS
import stop_test as stop
import thermal_control_test as h
import thermal_pwm_test as pwm

ROOTS = ("openq5_start_job", "openq5_pause_job", "openq5_report_progress", "openq5_abort_print")
REGISTERS = [0x78540000+0x71*i for i in range(13)]


def call(m, name, job=FILE):
	require(name & 1)
	return m.run(name, (job,), REGISTERS, 1, 200000, 0)[0]


def valid_reader(sections, names):
	m = reader(sections)
	m.write(FILE+OFFSET, 5)
	m.write(LENGTH, 100)
	m.write(CURSOR, HISTORY+12)
	m.write(FLAGS, 0x82, 1)
	require(call(m, names["openq5_start_job"]) == 1 and not m.events)
	require(m.read(FLAGS, 1) == 0x80 and m.read(CURSOR) == HISTORY)
	require(m.read(FILE+ACTIVE, 1) == m.read(STATUS, 1) == 1)
	m.write(CURSOR, HISTORY+20)
	for _ in range(2):
		m.write(FLAGS, 0x82, 1)
		require(call(m, names["openq5_pause_job"]) == 1 and not m.events)
		require(not m.read(FILE+ACTIVE, 1) and m.read(STATUS, 1) == 2 and m.read(FLAGS, 1) == 0x80)
		require(m.read(POSITION) == m.read(FILE+OFFSET) == 5 and m.read(CURSOR) == HISTORY+20)
	for at in (0, 5, 0xffffffff):
		m.write(FILE+OFFSET, at)
		m.write(LENGTH, 0xffffffff)
		saved = m.cpu.mem_read(SRAM, DATA)
		require(call(m, names["openq5_report_progress"]) == 1)
		require(reports.output(m) == f"SD printing byte {at}/4294967295\r\n".encode())
		require(m.cpu.mem_read(SRAM, DATA) == saved)
	m.write(FILE+OFFSET, 5)
	m.write(LENGTH, 100)
	require(call(m, names["openq5_start_job"]) == 1 and m.read(CURSOR) == HISTORY+20)
	require(m.read(FILE+ACTIVE, 1) == m.read(STATUS, 1) == 1)
	m.write(FLAGS, 0x86, 1)
	require(call(m, names["openq5_pause_job"]) == 1)
	require(not m.read(FILE) and not m.read(LOCKS) and not m.read(STATUS, 1))
	require(not m.read(FILE+ACTIVE, 1) and m.read(FLAGS, 1) == 0x80)
	require(call(m, names["openq5_report_progress"]) == 1 and reports.output(m) == b"Not SD printing\r\n")


def rejected(sections, names):
	for root, address in product(ROOTS, (0, FILE+4)):
		m = reader(sections)
		before = m.cpu.mem_read(SRAM, DATA)
		require(not call(m, names[root], address) and not m.events)
		require(m.cpu.mem_read(SRAM, DATA) == before)
	for address, value, width in ((FILE+4, 42, 2), (LOCKS, 0, 4), (LOCKS+10, 0x100, 2),
			(FLAGS, 0x84, 1), (stop.FATAL, SRAM+0x200, 4), (POSITION, 101, 4)):
		m = reader(sections)
		m.write(address, value, width)
		before = m.cpu.mem_read(SRAM, DATA)
		require(not call(m, names["openq5_start_job"]) and not m.events)
		require(m.cpu.mem_read(SRAM, DATA) == before)


def abort(sections, names, tools, bed, stale):
	m = reader(sections)
	if stale:
		m.write(FILE+4, 42, 2)
	m.write(FILE+ACTIVE, 1, 1)
	m.write(STATUS, 1, 1)
	m.write(PRINT+5, 1, 1)
	m.write(FLAGS, 0x87, 1)
	m.write(RECORD, 0xa8, 1)
	m.write(h.TUNE, 0, 1)
	m.write(h.CONFIG+0x74, bytes([tools, bed]))
	# Use the actual controller slots. The optional second tool has no
	# second pin. The fan latch and the unused slots must survive.
	heaters = stop.HEATERS[:tools]+((h.BED,) if bed else ())
	m.write(h.DERIVED+0x34, len(heaters), 1)
	m.write(h.DERIVED+0x31, tools+2, 1)
	for index, heater in enumerate(heaters):
		m.write(h.TABLE+4*index, heater)
		m.write(heater, index, 1)
		m.write(heater+12, h.f(60))
	initial = b"\xff\x37\x80\x3c\x69"
	m.write(h.DUTY, initial)
	m.write(pwm.LATCH, initial)
	latched = bytearray(initial)
	latched[0] = 0
	if bed:
		latched[tools] = 0
	closes = []

	def check():
		require(not any(m.read(heater+12) for heater in heaters))
		require(m.cpu.mem_read(h.DUTY, 5) == bytes(len(heaters))+initial[len(heaters):])
		require(m.cpu.mem_read(pwm.LATCH, 5) == latched and m.read(h.TUNE, 1) == 255)
		require([e for e in m.events if e[0] == "write"] ==
			[("write", port+4, 4, bit) for port, bit in pwm.PORTS[:1+bed]])

	def before_close(cpu, pc, width, user):
		check()
		closes.append(pc)

	close = names["q5_file_close"] & ~1
	m.cpu.hook_add(uc.UC_HOOK_CODE, before_close, None, close, close)
	require(call(m, names["openq5_abort_print"]) == int(not stale))
	check()
	require(closes == [close] and m.read(RECORD, 1) == 0xa8)
	require(m.read(FILE) == m.read(LOCKS) == (VOLUME if stale else 0))
	require(not m.read(FILE+ACTIVE, 1) and not m.read(STATUS, 1) and not m.read(PRINT+5, 1))
	require(m.read(FLAGS, 1) == 0x80 and not reports.output(m))


def verify(sections, names):
	valid_reader(sections, names)
	rejected(sections, names)
	for tools, bed, stale in product((1, 2), (0, 1), (False, True)):
		abort(sections, names, tools, bed, stale)
	return dict(reader_calls=9, rejected=14, abort=8)
