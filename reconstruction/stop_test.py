"""Check motor and heater stop requests, the fatal latch and M999."""
from itertools import product
from struct import unpack

import unicorn as uc
from unicorn import arm_const as arm

from machine import EXIT, FLASH, REGS, SP, require
import reports
from thermal_targets_test import CONFIG, TOOLS, FIRST, BED, bits, prepare

MOTION = 0x20001f18
FLAGS = MOTION+0x10c
MESSAGE = 0x20000700
FATAL = 0x200024b8
ACTIVE = 0x200090e0+0x46c
HEATERS = (FIRST, FIRST+0x9c, BED)
TARGETS = (205, 215, 65)


def fixture(pair, buffered):
	prepare(pair, buffered)
	pair.write(0x2000a5d8, len(HEATERS), 1)
	for i, (h, target) in enumerate(zip(HEATERS, TARGETS)):
		pair.write(h+12, bits(target))
		pair.write(h+0x48, 0xff, 1)
		if i < 2:
			pair.write(TOOLS+0x9c*i+0x14, bytes([29+i, i]))
	pair.write(MESSAGE, b"Test error\0")


def requests(pair):
	services = ("pin_write", "disable_extruders", "set_hotend_target", "set_bed_target", "report_temperature")
	with pair.intercept(*services):
		def recorder(name, count):
			def record(m, *args):
				m.events.append((name, *args[:count]))
			return record

		pair.reset()
		for name, count in zip(services, (2, 0, 4, 2, 1)):
			pair.mock(name, recorder(name, count))
		for masked, motors, flags, tools, level in product((0, 1), (0, 1, 2, 0xffffffff),
				(0, 1, 0x800, 0xffff, 0xf7fe), (-1, 0, 1, 2, 6), (0, 1, 3, 5, 7)):
			pair.write(FLAGS, flags, 2)
			pair.write(CONFIG+0x74, tools & 255, 1)
			pair.write(CONFIG+0xf9, bytes([level & 1, level & 2, level & 4]))
			pair.call("stop_machine", motors, masked=masked)
			want = []
			if not (flags & 0x800 or (flags & 1 and motors)):
				flags |= 1
				want = [("pin_write", pin, int(not (level & (1 << i)))) for i, pin in enumerate((49, 13, 34))]
				want.append(("disable_extruders",))
				if not motors:
					flags |= 0x800
					want += [("set_hotend_target", 0, i, 0, 0) for i in range(tools)]
					want.append(("set_bed_target", 0, 0))
				want.append(("report_temperature", 0))
			require(pair.original.events == want and pair.original.read(FLAGS, 2) == flags)


def fatal(pair, buffered):
	def move(m, x, y, z, e):
		sp = m.cpu.reg_read(arm.UC_ARM_REG_SP)
		m.events.append(("move", x, y, z, e, *unpack("<3I", m.cpu.mem_read(sp, 12))))

	def wait(m, *_):
		m.events.append(("wait",))

	for z, flags in product((bits(-15), bits(185)-1, bits(185), bits(185)+1, bits(200), 0x7fc00000),
			(0, 1, 0x800)):
		fixture(pair, buffered)
		pair.write(FLAGS, flags, 2)
		pair.write(MOTION+0x1a4, bits(10))
		pair.write(MOTION+0x1a8, bits(190))
		pair.write(MOTION+0xe0, z)
		pair.write(MOTION+0x34, bits(80.25))
		pair.write(MOTION+0xc4, bits(50))
		pair.mock("relative_move", move)
		pair.mock("wait_motion", wait)
		pair.call("fatal_stop", MESSAGE, limit=500000)
		m = pair.original
		require(m.read(FATAL) == MESSAGE)
		want = [("wait",)]
		if z in (bits(-15), bits(185)-1):
			want.insert(0, ("move", 0, 0, 802, 0, bits(50), 1, 1))
		require([e for e in m.events if e[0] in ("move", "wait")] == want)
		require(b"fatal:Test error" in reports.output(m))
		require(b"heaters disabled" in reports.output(m))
		# This path calls the motor-only stop. Check the actual targets
		# independently of the text printed to the serial port.
		require([m.read(h+12) for h in HEATERS] == [bits(t) for t in TARGETS])
		pair.call("fatal_report")
		require(not m.read(FATAL) and b"Continue from fatal state" in reports.output(m))
		require(all(m.read(h+0x48, 1) == 0xe6 for h in HEATERS))
		if flags != 0x800:
			pair.call("stop_machine", 0, limit=500000)
			require(all(not m.read(h+12) for h in HEATERS))
			require(m.read(FLAGS, 2) & 0x801 == 0x801)


def active_print(pair):
	m = pair.original
	hits = []
	def boundary(cpu, pc, size, data):
		# Stop at the call instruction. Its target is outside the mapped application.
		require(cpu.reg_read(arm.UC_ARM_REG_SP) == SP-24 and m.read(SP-4) == EXIT | 1)
		hits.append(m.read(FATAL))
		cpu.reg_write(REGS[4], m.read(SP-8))
		cpu.reg_write(arm.UC_ARM_REG_SP, SP)
		cpu.reg_write(arm.UC_ARM_REG_PC, EXIT | 1)

	pc = FLASH+0x29b38
	hook = m.cpu.hook_add(uc.UC_HOOK_CODE, boundary, None, pc, pc)
	m.cpu.ctl_flush_tb()
	try:
		for active in (1, 2, 255):
			pair.reset()
			pair.write(ACTIVE, active, 1)
			pair.call("fatal_stop", MESSAGE)
			require(not m.events)
		require(hits == [MESSAGE]*3)
	finally:
		m.cpu.hook_del(hook)
		m.cpu.ctl_flush_tb()


def verify(pair):
	requests(pair)
	with pair.intercept("buffer_write", "nv_read", "nv_write", "wait_motion", "relative_move"):
		for buffered in (False, True):
			fatal(pair, buffered)
	active_print(pair)
