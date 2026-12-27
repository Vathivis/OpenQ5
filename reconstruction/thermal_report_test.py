"""Check temperature reports, watchdog, UART bytes, buffered chunks and error flags."""
from itertools import product
from struct import pack

import unicorn

from machine import require
import reports

TOOLS = 0x20001324
TABLE = 0x20001724
CONFIG = 0x2000a448
BED = 0x200016cc
DUTY = 0x2000ce08
FLAGS = 0x20002024
COUNT = 0x2000a5d8


def state(pair, count, bed):
	pair.write(CONFIG + 0x74, bytes([count, bed]))
	pair.write(COUNT, count + (bed == 1), 1)
	pair.write(TABLE + 0x24, TOOLS + 0x9c*max(0, count-1))
	for i in range(count + 1):
		heater = TOOLS + i*0x9c + 0x30 if i < count else BED
		pair.write(TABLE + i*4, heater)
		pair.write(heater, i, 1)
		pair.write(heater + 4, pack("<hxxff", 300 + 50*i, 25.0625 - 16*i, 210.0 if i < count else 60.0))
		pair.write(DUTY + i, 255 - 13*i, 1)


def changed_count(pair):
	# Exercise 0x30df8 with a synthetic change between the two count reads.
	# With stable RAM the second comparison always prints "Other:".
	def read_count(cpu, access, address, size, value, reads):
		reads.append(address)
		if len(reads) == 2:
			cpu.mem_write(address, b"\0")

	for bed in (0, 1):
		state(pair, 1, bed)
		pair.write(COUNT, 1, 1)
		pair.write(FLAGS, 4, 1)
		count = CONFIG + 0x74
		hooks = [m.cpu.hook_add(unicorn.UC_HOOK_MEM_READ, read_count, [], count, count) for m in pair.machines]
		try:
			require(pair.call("report_heater_error", results=1) == 1)
			out = reports.output(pair.original)
			require(out.startswith(b"extruder 0" if bed else b": working"), bed, out)
		finally:
			for m, hook in zip(pair.machines, hooks):
				m.cpu.hook_del(hook)


def verify(pair):
	with pair.intercept("buffer_write"):
		for buffered in (False, True):
			pair.reset()
			reports.configure(pair, buffered)
			changed_count(pair)
			for count, bed, kind, tune in product((0, 1, 2, 6), (0, 1, 2), (0, 1), (0, 1, 255)):
				state(pair, count, bed)
				pair.write(CONFIG + 7, kind, 1)
				pair.write(TABLE + 0x21, tune, 1)
				pair.call("periodic_temperature_report", limit=500000)
				standard = reports.output(pair.original)
				pair.call("report_temperature", 0, limit=500000)
				require(reports.output(pair.original) == standard)
				pair.call("report_temperature", 1, limit=500000)
				out = reports.output(pair.original)
				require((b" RAW" in out) == bool(count))
				require((b" B:" in out) == bool(count and kind and bed == 1))
				if count:
					require(out.endswith(b"\n" if buffered else b"\r\n"))
				else:
					require(not out)
			for count, bed, flags in product((0, 1, 2, 6), (0, 1), (0, 4, 255)):
				state(pair, count, bed)
				pair.write(FLAGS, flags, 1)
				for value in (-11., -10.999, -10., 0., 300., 300.99, 301., float("inf"), float("nan")):
					for i in range(count + bed):
						heater = pair.original.read(TABLE + i*4)
						pair.write(heater + 8, pack("<f", value))
						pair.write(heater + 0x48, (i % 4)*8, 1)
					result = pair.call("report_heater_error", results=1, limit=500000)
					require(result == bool(flags & 4))
					out = reports.output(pair.original)
					require((b"dry run" in out) == bool(result))
					if result and count:
						require(out.startswith(b"Other:"))
