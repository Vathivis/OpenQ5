# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Run standalone C feedback on the same input as the Python device model."""
from pathlib import Path
from struct import unpack

from build import SRC
from machine import SRAM, require
from native_delta_test import Q5, machine, MACHINE
from native_executor_test import UNITS, DONE, PAUSE, STOP
from native_model import Algorithms
from native_program_file_test import STREAM, DISK, disk, install, example

VIEW = SRAM+0x2000
DEMO, GRID, FILE = range(3)
RUNNING, HELD, FINISHED, REJECTED, CANCELLED = range(1, 6)


def run():
	here = Path(__file__).parent
	a = Algorithms("preview", *UNITS, "preview", "program_file",
		extra=(SRC/"sd_file.c", SRC/"sd_fat.c", here/"native_card_fixture.c", here/"native_preview_fixture.c"))
	a.set(MACHINE, machine(Q5))

	def start(source, n=13, rim=89, file=0):
		return a.call("preview_begin", VIEW, MACHINE, source, n, rim, file)

	def run_to(state):
		for _ in range(500):
			got = a.call("preview_batch", VIEW, 1024, limit=8000000)
			if got != RUNNING:
				break
		require(got == state, got, state)
		return unpack("<14I", a.memory(VIEW, 56))

	def executor():
		return unpack("<8I", a.memory(VIEW+108, 32))

	def frozen():
		before = a.memory(VIEW, 3000)
		a.call("preview_step", VIEW)
		require(a.memory(VIEW, 3000) == before)

	def finish():
		p = run_to(HELD)
		frozen()
		require(executor()[0] == PAUSE and p[10] == 110)
		require(a.call("preview_continue", VIEW))
		f = run_to(FINISHED)
		require(f[7:11] == (18262, 18030, 17872, 459))
		require(executor()[0] == DONE and executor()[6:] == (24, 0))
		frozen()
		return f

	require(start(DEMO))
	require(a.call("preview_batch", VIEW, 100, limit=1000000) == RUNNING)
	a.call("preview_pause", VIEW)
	frozen()
	require(a.call("preview_continue", VIEW))
	first = finish()
	raw = example()
	require(install(a, raw, (5, 9, 3)) and start(FILE, file=STREAM))
	second = finish()
	require(second[6] == len(raw) and second[2:6] == first[2:6] and not disk(a)[3])
	# Start M220 five bytes before the FAT32 cluster boundary. Apply
	# both multiples to one move, then reset them after the pause.
	tuned = raw.replace(b"G1 X5", b"M220 S75\nM221 S80\nG1 X5").replace(b"M25\n", b"M25\nM220\nM221\n")
	require(tuned[1019:1027] == b"M220 S75")
	require(install(a, tuned, (5, 9, 3)) and start(FILE, file=STREAM))
	p = run_to(HELD)
	require(p[10] == 88 and executor()[0] == PAUSE)
	require(a.call("preview_continue", VIEW))
	p = run_to(FINISHED)
	require(p[7:11] == (18262, 18030, 17872, 437) and p[3] > first[3], p)
	require(p[6] == len(tuned) and executor()[6:] == (28, 0) and not disk(a)[3])
	print("PASS FAT32 speed and flow changes across a cluster boundary, pause and reset")
	for n, rim in ((5, 0), (10, 0), (13, 89)):
		require(start(GRID, n, rim))
		p = run_to(FINISHED)
		require(p[13] == n*n and not p[10] and executor()[6] == 2, p)
		print("PASS standalone G33", n, "by", n, "rim", rim, "events", p[2], "simulated ms", p[3]+p[4]//1000)
	require(not start(GRID, 14) and not start(FILE))
	for source in (DEMO, GRID):
		require(start(source))
		for _ in range(20):
			require(a.call("preview_batch", VIEW, 1024, limit=8000000) == RUNNING)
		a.call("preview_cancel", VIEW)
		run_to(CANCELLED)
		require(executor()[0] == STOP and not a.call("preview_continue", VIEW))
		frozen()
	require(install(a, b"G28\nG33\n", (5,)) and start(FILE, file=STREAM))
	run_to(REJECTED)
	require(executor()[0] == STOP and not disk(a)[3])
	require(install(a, raw, (5, 9, 3)) and start(FILE, file=STREAM))
	a.set(DISK, b"\x01")
	run_to(REJECTED)
	require(executor()[0] == STOP and not disk(a)[3])
	print("PASS standalone C simulation with both program sources, pause, resume, cancel and card errors")


if __name__ == "__main__":
	run()
