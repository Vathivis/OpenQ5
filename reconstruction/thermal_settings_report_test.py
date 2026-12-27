"""Check complete EPR reports, their source reads and output ordering."""
from itertools import product
from random import Random

import unicorn

from machine import require
import reports
from thermal_epr_test import MIRROR
from thermal_control_test import CONFIG, DERIVED


def run(pair, geometry, tools, bed, probe, segments, buffered, mirror):
	pair.reset()
	reports.configure(pair, buffered)
	pair.write(MIRROR, mirror)
	pair.write(CONFIG+4, geometry, 1)
	pair.write(CONFIG+0x74, bytes([tools, bed]))
	pair.write(CONFIG+0xbc, probe, 1)
	pair.write(DERIVED+0x7e, segments, 1)
	pair.call("report_settings", limit=6000000)
	m = pair.original
	lines = reports.output(m).splitlines()
	tool_count = tools if tools <= 127 else 0
	expected = 37 + 4*(geometry == 3) + 2*(segments == 1) + 15*(probe == 1) + 7*(bed == 1)
	expected += 18*tool_count + 2*(tool_count >= 2)
	require(len(lines) == expected, len(lines), expected)
	fields = [int(line.split()[1]) for line in lines]
	require(fields[:6] == [1028, 75, 129, 125, 79, 83])
	require((881 in fields) == (geometry == 3) and (3 in fields) == (geometry != 3))
	require((891 in fields) == (segments == 1) and (1044 in fields) == (probe == 1))
	require((106 in fields) == (bed == 1) and (1012 in fields) == (tool_count >= 2))
	for i in range(tool_count):
		require(200 + i*100 in fields)
		if i < 6:
			require(sum(f"Extr.{i+1} ".encode() in line for line in lines) == 18)
	require(bytes(m.cpu.mem_read(MIRROR, len(mirror))) == mirror)


def verify(pair):
	rng = Random(0x367fc)
	with pair.intercept("buffer_write"):
		for buffered in (False, True):
			for geometry, tools, bed, probe, segments in (
					(0, 0, 0, 0, 0), (3, 1, 1, 1, 1), (3, 2, 0, 1, 0), (0, 2, 1, 1, 1),
					(2, 6, 1, 0, 1), (255, 255, 2, 2, 2), (3, 3, 0, 0, 0)):
				run(pair, geometry, tools, bed, probe, segments, buffered, rng.randbytes(1100))
		# Compare the mirror loads too. Keep this hook separate from normal
		# execution because it changes how Unicorn translates the ARM blocks.
		def read(cpu, access, addr, size, value, m):
			m.events.append(("read-setting", addr - MIRROR, size))

		hooks = [m.cpu.hook_add(unicorn.UC_HOOK_MEM_READ, read, m, MIRROR, MIRROR + 1099) for m in pair.machines]
		try:
			for m in pair.machines:
				m.cpu.ctl_flush_tb()
			for geometry in (0, 3):
				run(pair, geometry, 2, 1, 1, 1, True, bytes(1100))
				require(sum(e[0] == "read-setting" for e in pair.original.events) == (103 if geometry else 99))
		finally:
			for m, h in zip(pair.machines, hooks):
				m.cpu.hook_del(h)
				m.cpu.ctl_flush_tb()


def verify_extended(pair):
	rng = Random(0x37e38)
	with pair.intercept("buffer_write"):
		for cfg in product((0, 3), (0, 1, 2, 6), (0, 1), (0, 1), (0, 1), (False, True)):
			run(pair, *cfg, rng.randbytes(1100))
