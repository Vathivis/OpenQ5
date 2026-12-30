# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Exercise the DEV-06 board without a port, a card or a printer."""
import sys
from unittest.mock import patch

import unicorn as uc
from unicorn import arm_const as arm

from controller_client import result, timing
import controller_test as prev
from diagnostic_f103 import check
from firmware_f103 import NEXT, images
from firmware_test import touch
from native_program_file_test import example
import timing_test as legacy

IDENTITY = "FIRMWARE_NAME:OpenQ5 F103 DEV-06"


# Interrupt a real response after its line ending. The next group of
# compares must advance the device even while the PC is reading a report.
def interrupted_report(b, line, count):
	b.interrupt(b"TIMING?\n")
	b.empty = 0
	b.tx.clear()

	def pause(cpu, pc, size, data):
		if b.tx.endswith(b"\n") and b.tx.count(10) == line:
			cpu.emu_stop()

	cpu = b.u
	hook = cpu.hook_add(uc.UC_HOOK_CODE, pause)
	# The UART loop has already executed at startup. Instrument it again.
	cpu.ctl_flush_tb()
	try:
		cpu.emu_start(cpu.reg_read(arm.UC_ARM_REG_PC) | 1, 0, count=200000)
	finally:
		cpu.hook_del(hook)
	check(len(b.tx) > 0 and b.tx.count(10) == line, bytes(b.tx))
	check(cpu.reg_read(arm.UC_ARM_REG_PRIMASK) == 0, "Interrupts masked across UART output")
	first = bytes(b.tx).decode("ascii").splitlines()
	for _ in range(count):
		b.fire()
	rest = b.transact()
	check(rest[-1:] == ["ok"])
	return first+rest[:-1]


def snapshots(raw, names, *, previous=False):
	b = legacy.Timed(raw, names).boot()
	b.schedule("FAST")
	for _ in range(45):
		b.fire()
	for boundary in ((2,) if previous else (2, 1, 3)):
		before = b.interrupts
		msg = timing(interrupted_report(b, boundary, 6))
		check(msg.status == "RUNNING" and msg.events == msg.interrupts == before, msg)
		# DEV-05 sent events=45 with steps=51. Keep this exact baseline.
		n = before+6 if previous else before
		check(msg.steps == (n, n, n, 0), msg)
		newer = timing(b.command("TIMING?")[:-1])
		check(newer.events == newer.interrupts == before+6)
		check(newer.steps == (newer.events,)*3+(0,) and newer.elapsed_us > msg.elapsed_us)
	b.expect("TIMING CANCEL", "ok")
	b.closed()
	print("PASS", "original DEV-05 45/51 case" if previous else "consistent snapshots across three UART boundaries",
		flush=True)


def overrides(raw, names):
	job = example().replace(b"G1 X5", b"M220 S75\nM221 S80\nG1 X5").replace(b"M25\n", b"M25\nM220\nM221\n")
	for display in (0x8552, 0x9341):
		b = legacy.Timed(raw, names, display).boot()
		prev.fixture(b, job)
		prev.select_job(b)
		prev.open_job(b)
		p = result(prev.reach(b, 2)[:-1])
		check(p.steps[3] == 88 and p.commands == 18)
		touch(b, 68, 182)
		p = result(prev.reach(b, 3)[:-1])
		check(p.steps == (18262, 18030, 17872, 437) and p.ms > 104544, p)
		check(p.commands == 28 and p.consumed == len(job) and not p.fault and not p.detail)
		b.idle()
		b.closed()
	print("PASS SD preview with speed and flow changes on both panels", flush=True)


def verify(raw, slots, names, *, common=True):
	with patch.object(legacy, "IDENTITY", IDENTITY), patch.object(legacy, "TIMED", NEXT), \
			patch.object(prev, "CONTROL", NEXT):
		snapshots(raw, names)
		overrides(raw, names)
		if common:
			legacy.verify(raw, slots, names)


if __name__ == "__main__":
	check(len(sys.argv) == 1)
	old, _, symbols = images(True, revision=5)
	snapshots(old, symbols, previous=True)
	verify(*images(True, revision=6))
