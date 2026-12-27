"""Check command precedence, communication test mode and the wait before a tool change."""
from itertools import product

from machine import require
import reports
import thermal_periodic_test as periodic
from receiver import DEBUG, SLOT, TICKS


def record(pair):
	def select(m, tool, *_):
		require(not m.read(periodic.PENDING))
		m.events.append(("tool", tool))
	pair.mock("select_extruder", select)
	for label in ("dispatch_g", "dispatch_m"):
		pair.mock(label, lambda m, slot, *_, name=label: m.events.append((name, slot)))


def routing(pair):
	pair.reset()
	reports.configure(pair, True)
	record(pair)
	pair.write(TICKS, 0x12345678)
	for mask, debug, code in product(range(8), (0, 1, 4, 8, 16, 20, 255), (0, 110, 111, 112, 999, 65535)):
		fields = (mask & 3)*2 + (512 if mask & 4 else 0)
		pair.write(DEBUG, debug, 1)
		pair.write(SLOT, fields, 2)
		pair.write(SLOT+6, code, 2)
		pair.write(SLOT+88, 247, 1)
		pair.write(periodic.LAST_ACTIVE, 0)
		pair.call("dispatch_command", SLOT)
		m = pair.original
		if debug & 16 and (mask & 2 or (mask & 1 and code != 111)):
			require(m.read(periodic.LAST_ACTIVE) == 0x12345678 and not m.events)
		elif mask & 2:
			require(m.events == [("dispatch_g", SLOT)])
		elif mask & 1:
			require(m.events == [("dispatch_m", SLOT)])
		elif mask & 4:
			require(m.events == [("tool", 247)])
		else:
			require(reports.output(m) == (b"Unknown command:\n" if debug & 4 else b""))


def wait(pair):
	def drain(m, *_):
		count = m.read(periodic.PENDING)
		require(count)
		m.events.append(("receive", count))
		m.write(periodic.PENDING, count-1)
		m.write(periodic.DUE, 1, 1)

	for moves, count, due, sleep in product((1, 2, 6), (0, 99, 255), (0, 1, 2, 5), (0, 1)):
		periodic.setup(pair)
		record(pair)
		pair.mock("receive_commands", drain)
		pair.write(SLOT, 512, 2)
		pair.write(SLOT+88, 2, 1)
		pair.write(periodic.SLEEP, sleep, 1)
		pair.write(periodic.DELAY, 1)
		pair.write(periodic.ELAPSED, moves)
		pair.write(periodic.WAKE, sleep, 1)
		pair.write(periodic.PENDING, moves)
		pair.write(periodic.REPORTS, due, 1)
		pair.write(periodic.COUNT, count, 1)
		pair.call("dispatch_command", SLOT, limit=2000000)
		events = pair.original.events
		require([e[1] for e in events if e[0] == "receive"] == list(range(moves, 0, -1)))
		require(events[-1] == ("tool", 2))


def verify(pair):
	with pair.intercept("dispatch_g", "dispatch_m", "select_extruder", "receive_commands",
			"buffer_write", "nv_read", "nv_write", *periodic.SERVICES):
		routing(pair)
		wait(pair)
