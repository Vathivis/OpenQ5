"""Check LCD identification, fallback reads, bus configuration and controller writes."""
from contextlib import contextmanager, ExitStack
from functools import partial
from itertools import product
from random import Random
from struct import pack
from unittest.mock import patch

from display_bus import lcd, PANEL, COMMAND, DATA
from machine import require

FSMC = 0xa0000000
CONFIG, READ, WRITE = 0x20003000, 0x20003100, 0x20003200


@contextmanager
def fsmc(pair):
	for m in pair.machines:
		m.banks[FSMC] = bytearray(4096)
		m.cpu.mmio_map(FSMC, 4096, m.port_read, FSMC, m.port_write, FSMC)
	try:
		yield
	finally:
		for m in pair.machines:
			m.cpu.mem_unmap(FSMC, 4096)
			del m.banks[FSMC]


def registers(pair):
	rng = Random(0x5f134)
	pair.reset()
	for bank, kind, extended in product((0, 2, 4, 6), (0, 4, 8, 9), (0, 0x4000, 0x4001)):
		pair.write(READ, rng.randbytes(28))
		pair.write(WRITE, rng.randbytes(28))
		pair.write(CONFIG, pack("<III", bank, rng.getrandbits(4), kind)+rng.randbytes(32)
			+pack("<IIII", extended, 0x80000, READ, WRITE))
		pair.call("lcd_fsmc_configure", CONFIG)
		for enabled in (1, 0, 2, -1):
			pair.call("lcd_fsmc_enable", bank, enabled)
		pair.call("lcd_delay", rng.getrandbits(32))


def controllers(pair):
	# A second register-0 result below 255 or equal to 65535 selects D3.
	# An unrecognized result then selects 04, even after D3.
	cases = (
		(0x9320, 0, [0x9320]),
		(0x9300, 0, [0xffff, 0, 0, 0x93, 0]),
		(0x9331, 0, [0x9331]),
		(0x8989, 0, [0xff, 1, 2, 0x89, 0x89]),
		(0x9325, 0, [0x9325]),
		(0x9328, 0xee, [0x9328]),
		(0x1505, 0, [0x1505]),
		(0x1505, 0xee, [0x1505]),
		(0x9341, 0xee, [0xfe, 0xcafe, 0x805, 0x93, 0x41]),
		(0x8552, 0, [0, 1, 2, 3, 4, 0, 5, 0x85, 0x52]),
		(0x9919, 0xee, [0xcafe, 1, 2, 0x99, 0x19]),
		(0x9341, 0, [0xffff, 0, 0, 0x93, 0x41])
	)
	for index, (id_code, rotate, reads) in enumerate(cases):
		pair.reset()
		pair.write(0x2000a444, rotate, 1)
		pair.feed(DATA, [0xa55a, *reads])
		full = index == len(cases)-1
		pair.call("gui_init" if full else "lcd_init", results=int(full), limit=0)
		require(pair.original.read(PANEL, 2) == id_code)
		events = pair.original.events
		require(("write", FSMC, 4, 0x1011) in events)
		require(("write", FSMC+4, 4, 0x3c0f) in events)
		require(("write", FSMC+0x104, 4, 0x0fffffff) in events)
		commands = [value for op, address, size, value in events if op == "write" and address == COMMAND]
		require(commands[0] == 0)
		if id_code == 0x9341:
			require(0xe0 in commands and 0xe1 not in commands)
		if full:
			require(len(events) > 320*240)
			require(pair.call("gui_pump", results=1) == 1)


def verify(pair):
	with fsmc(pair), lcd(pair):
		registers(pair)
		# A per-instruction counter slows down the four-million-step reset.
		# Retain a wall-clock limit while running both unmodified loops.
		with ExitStack() as timeouts:
			for m in pair.machines:
				start = partial(m.cpu.emu_start, timeout=30000000)
				timeouts.enter_context(patch.object(m.cpu, "emu_start", start))
			controllers(pair)
		# Discard translations made without the instruction-count hook.
		# Later suites install temporary service hooks on the same routines.
		for m in pair.machines:
			m.cpu.ctl_flush_tb()
