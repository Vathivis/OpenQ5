"""Run the mapped startup callers through return with explicit service effects."""
from contextlib import contextmanager, ExitStack
from itertools import product
from random import Random
from struct import pack

from elftools.elf.elffile import ELFFile
import unicorn as uc
from unicorn import arm_const as arm

import board_link as board
import build
from machine import FLASH, REGS, require
import printer_setup_test as printer
import sd_config_init as config
from sd_files import FILE
from startup_test import MOTION, MIRROR, TIMERS
import thermal_timer_test as timers


@contextmanager
def answer(pair, stage, reply):
	"""Keep the original stack frame and skip only the unavailable call."""
	offset, = (pc for pc, value in board.STOPS.items() if stage == value)
	third = stage == board.CONSTRUCTOR
	with (build.OUT/"compare.elf").open("rb") as stream:
		adapter = build.symbols(ELFFile(stream))["openq5_resume"] & ~1

	def hook(u, pc, width, m):
		stock = m is pair.original
		if stock:
			if third and u.reg_read(REGS[4]) != FLASH+0x730f8:
				return
			require(width == (2 if third else 4))
			if third:
				require(u.reg_read(REGS[5]) == FLASH+0x73100)
			else:
				require(u.reg_read(REGS[0]) == FILE)
			m.boundary_hits[offset] += 1
			resume = (pc+width) | 1
		else:
			require(u.reg_read(REGS[0]) == stage and u.reg_read(REGS[1]) == (0 if third else FILE))
			resume = u.reg_read(arm.UC_ARM_REG_LR)
		m.events.append(("service", stage))
		value = reply(m)
		# None of these original callers may depend on the volatile registers
		# following a void service. The C adapter needs a continuation flag.
		u.reg_write(REGS[0], value if stock else 1)
		for index in (1, 2, 3, 12):
			u.reg_write(REGS[index], (value + index*0x10213) & 0xffffffff)
		u.reg_write(arm.UC_ARM_REG_PC, resume)

	with ExitStack() as cleanup:
		for m, pc in zip(pair.machines, (FLASH+offset, adapter)):
			cleanup.callback(m.cpu.ctl_flush_tb)
			handle = m.cpu.hook_add(uc.UC_HOOK_CODE, hook, m, pc, pc)
			cleanup.callback(m.cpu.hook_del, handle)
			m.cpu.ctl_flush_tb()
		yield


def constructors(pair, rng):
	def reply(m):
		require(m.read(TIMERS, 1) == 1 and m.read(MOTION+0x12c) == mirror)
		# This is a supplied effect. One field survives and the last
		# constructor clears the other when it builds the receive queues.
		m.write(FILE+0x45c, value)
		m.write(0x2000b95c, 0xdeadbeef)
		return value

	with answer(pair, board.CONSTRUCTOR, reply):
		for cursor, value, masked in product((0, FLASH+0x72f90, 0x20004a00, 0xffffffff),
				(0, 1, 0x82736455, 0xffffffff), (0, 1)):
			pair.reset(rng.randbytes(65536))
			mirror = rng.getrandbits(32)
			pair.write(MIRROR+0x400, mirror)
			require(pair.call("startup_constructors", cursor, results=1, masked=masked) == cursor)
			m = pair.original
			require(m.events == [("service", board.CONSTRUCTOR)])
			require(m.read(FILE+0x45c) == value and m.read(0x2000b95c) == 0)
			require(m.read(0x2000b95c+0x68) == 0)


def configuration(pair, rng):
	def reply(m):
		require(m.read(MIRROR+config.VERSION) == config.CURRENT)
		m.write(config.UI+0x228, pack("<3f", 80, 80, 400))
		m.write(config.UI+0x344, pack("<6f", 1, 2, 3, 10.625, -2.25, 4))
		m.write(config.UI+0x290, tools, 1)
		m.write(config.UI+0x1ed, 0, 1)
		m.write(config.UI+0x85, code, 1)
		return marker

	with pair.intercept("nv_read", "nv_write", "spi_read", "spi_write"), config.traces(pair), \
			answer(pair, board.CONFIG_FILE, reply):
		for probe, version, marker, tools, code in product((0, config.MAGIC), (0, config.CURRENT),
				(0, config.MARK), (1, 2), (0, 4, 255)):
			pair.reset(rng.randbytes(65536))
			pair.write(MIRROR+config.PROBE, probe)
			pair.write(MIRROR+config.VERSION, version)
			pair.write(MIRROR+0x608, 7, 1)
			config.configure(pair)
			config.spi(pair, marker)
			pair.call("config_init")
			m = pair.original
			require(m.events.count(("service", board.CONFIG_FILE)) == 1)
			require(m.cpu.mem_read(config.UI+0x35c, 24) == pack("<6i", 0, 0, 0, 850, -180, 0))
			require(m.read(config.UI+0x84, 1) == (code or (7 if version else 3)))
			require([e[1:] for e in m.events if e[0] == "spi_write"] == ([] if marker else config.SCRIPTS))


def setup(pair, rng):
	def reply(m):
		require(("select_extruder",) in m.events)
		m.write(FILE+0x46d, mounted, 1)
		return 0xffffffff if mounted else 0

	with pair.intercept(*printer.SERVICES), answer(pair, board.PRINT_SETUP, reply):
		for geometry, home, variant, mounted, masked in product((0, 3), (0, printer.bits(1)),
				range(4), (0, 1), (0, 1)):
			printer.prepare(pair, rng, geometry, int(geometry == 3), home, 1, variant)
			pair.call("printer_setup", masked=masked, limit=500000)
			m = pair.original
			require(m.events.count(("service", board.PRINT_SETUP)) == 1)
			require(m.read(FILE+0x46d, 1) == mounted)
			for timer in timers.TIMERS:
				timers.check(m, timer)


def changed_mode(pair, rng):
	# The original rechecks the geometry after home_delta. No normal
	# homing return was observed to change it. Supply the change here.
	def reply(m):
		require(("survey_move",) in m.events and ("select_extruder",) in m.events)
		return 0

	def survey(m, first, last, *_):
		require((first, last) == (0, 1))
		m.events.append(("survey_move",))
		m.write(MOTION+0x8c, bytes(m.cpu.mem_read(MOTION+0x9c, 12)))
		return variant & 1

	with pair.intercept(*printer.SERVICES), answer(pair, board.PRINT_SETUP, reply):
		for replacement, variant, masked in product((0, 2), range(4), (0, 1)):
			printer.prepare(pair, rng, 3, 1, printer.bits(1), 1, variant, after_home=replacement)
			pair.mock("survey_move", survey)
			pair.call("printer_setup", masked=masked, limit=500000)
			m = pair.original
			require(m.events.count(("survey_move",)) == 1 and ("delta_queue",) not in m.events)
			require(m.events.count(("service", board.PRINT_SETUP)) == 1)
			for timer in timers.TIMERS:
				timers.check(m, timer)


def verify(pair):
	rng = Random(0x72fa4)
	constructors(pair, rng)
	configuration(pair, rng)
	setup(pair, rng)
	changed_mode(pair, rng)
