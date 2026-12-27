"""Check reset clock transactions and startup through the call to main."""
from itertools import product
from random import Random

import unicorn as uc

from machine import FLASH, REGS, SRAM, require
from scatter_test import INITIAL
from terminal import compare_stop

CR = 0x40021000
CFGR = CR+4
CIR = CR+8
ACR = 0x40022000
VTOR = 0xe000ed08


def inputs(pair, rng, wait, ready, delay):
	cr, cfgr, flash = (rng.getrandbits(32) for i in range(3))
	# Model HSE stabilization and its separate confirmation read.
	control = [cr, cr | 1, (cr | 1) & 0xfef6ffff, (cr | 1) & 0xfef2ffff]
	config = [cfgr, cfgr & 0xf8ff0000]
	pre = (control[-1] | 0x10000) & ~0x20000
	control.extend([pre]*wait)
	if wait < 1280:
		control.append(pre | 0x20000)
	control.append(pre | (ready << 17))
	if ready:
		control.append(control[-1])
		start = (control[-1] | 0x1000000) & ~0x2000000
		control.extend([start]*delay + [start | 0x2000000])
		low = config[-1] & ~0x7f0000
		config.extend([low, low, low, low | 0x400, low | 0x400])
		configured = low | 0x1d0400
		config.extend([configured, configured] + [configured | 2]*delay + [configured | 10])
		pair.feed(ACR, [flash, flash | 0x10, (flash | 0x10) & ~3])
	pair.feed(CR, control)
	pair.feed(CFGR, config)
	return flash


def clock(pair, rng):
	for wait, ready, delay, masked in product((0, 1, 5, 1279, 1280), (0, 1), (0, 1, 8), (0, 1)):
		flash = inputs(pair, rng, wait, ready, delay)
		pair.call("clock_startup", masked=masked)
		writes = [e for e in pair.original.events if e[0] == "write"]
		require(writes[-1] == ("write", VTOR, 4, 0x08000000))
		require(writes[5] == ("write", CIR, 4, 0x9f0000))
		require(len(writes) == (19 if ready else 8), writes)
		require([w[3] for w in writes if w[1] == ACR] == (
			[flash | 0x10, (flash | 0x10) & ~3, (flash | 0x12) & ~1] if ready else []))


def start(pair, rng):
	initial = bytes(pair.original.cpu.mem_read(FLASH+0x731fc, 0x216))
	for reset, ready, status in product((False, True), (0, 1), (0, 1, 0x80000000, 0xffffffff)):
		pair.reset(rng.randbytes(65536))
		pair.write(INITIAL, initial)
		if reset:
			inputs(pair, rng, 2 if ready else 1280, ready, 2)

		def constructors(m, next_record, *_):
			if m is pair.original:
				require(next_record == FLASH+0x72f90)
			require(m.cpu.mem_read(SRAM+0x28b8, 0xa5d4) == bytes(0xa5d4))
			m.events.append(("constructed",))
			return FLASH+0x72f90

		def application(m, *_):
			require(m.events[-1] == ("constructed",))
			m.events.append(("main",))
			return status

		def monitor(m, entry, handles):
			def exit_call(cpu, pc, size, data):
				m.events.append(("exit", cpu.reg_read(REGS[0])))
				cpu.emu_stop()

			def check():
				require(m.events[-3:] == [("constructed",), ("main",), ("exit", status)])
				if reset:
					require(m.events[-4] == ("write", VTOR, 4, 0x08000000))
				else:
					require(len(m.events) == 3)

			key = "q5_application_exit"
			pc = FLASH+pair.offsets[key] if m is pair.original else pair.entries[key]
			handles.append(m.cpu.hook_add(uc.UC_HOOK_CODE, exit_call, None, pc, pc))
			return check

		with pair.intercept("startup_constructors", "main"):
			pair.mock("startup_constructors", constructors)
			pair.mock("main", application)
			name = "reset_handler" if reset else "application_start"
			compare_stop(pair, name, (INITIAL,), monitor, limit=600000)


def verify(pair):
	rng = Random(0x72bbc)
	pair.reset()
	for masked in (0, 1):
		require(pair.call("runtime_required", results=1, masked=masked) == 1)
	clock(pair, rng)
	start(pair, rng)
