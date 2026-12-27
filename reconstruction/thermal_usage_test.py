"""Check hotend usage accounting and the message after nonvolatile updates."""
from itertools import product
from random import Random
from struct import pack

from machine import require
import reports
import settings

COUNT = 0x2000a4bc
FLAGS = 0x20002026
TICK = 0x2000ce74
START = 0x200020e4
MM = 0x200020e8
TIME = settings.MIRROR + 0x7d
TABLE = 0x20001724


def verify(pair):
	rng = Random(0x366ae)
	with pair.intercept("nv_read", "nv_write", "buffer_write"):
		pair.reset()
		settings.configure(pair)
		for i in range(6):
			pair.write(TABLE + 4*i, 0x20004000 + i*0x80)
		for buffered in (False, True):
			reports.configure(pair, buffered)
			for count, target, total in product((0, 1, 2, 6), (0, 0x41700000, 0x41700001, 0x43480000),
					(0, 59, 3599, 86399, 90061, 0x7fffffff, 0x80000000, 0xffffffff)):
				pair.write(COUNT, count, 1)
				pair.write(TIME, pack("<If", total, 12.5))
				pair.write(MM, pack("<f", 1500))
				pair.write(START, 0xffffff00)
				pair.write(TICK, 744)
				for i in range(count):
					pair.write(0x2000400c + i*0x80, target if i == count-1 else 0)
				pair.call("report_print_usage")
				out = reports.output(pair.original)
				require(out.startswith(b"Printed filament:14.00m "))
				if total == 59:
					require((b"1 min" in out) == bool(count and target > 0x41700000), out)

			pair.write(COUNT, 0, 1)
			for flags, mm, elapsed in product((0, 4, 0xfb, 255), (0., -0., 1., -12.5, 1500., 1234567.625),
					(0, 999, 1000, 1001, 0xffffffff)):
				pair.write(settings.MIRROR, rng.randbytes(1100))
				pair.write(TIME, pack("<If", 86400, 2.5))
				pair.write(MM, pack("<f", mm))
				pair.write(FLAGS, flags, 1)
				pair.write(START, 0xfffffff0)
				pair.write(TICK, (0xfffffff0 + elapsed) & 0xffffffff)
				pair.call("store_print_usage")
				m = pair.original
				if mm == 0 or flags & 4:
					require(not m.events)
				else:
					require(m.read(TIME) == 86400 + elapsed//1000)
					require(m.read(FLAGS, 1) == flags | 4)
					require([e[1] for e in m.events if e[0] == "store"][:2] == [0x7d, 0x81])
					if mm == 1500:
						require(reports.output(m).startswith(b"Printed filament:5.50m "))
					pair.call("store_print_usage")
					require(not m.events)
