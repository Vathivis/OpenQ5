"""Check targets, hold and cancel timing, retraction, reports and usage updates."""
from itertools import product
from struct import pack, unpack

from unicorn import arm_const as arm

from machine import require
import reports
import settings

TOOLS = 0x20001324
FIRST = TOOLS + 0x30
TABLE = 0x20001724
BED = 0x200016cc
CONFIG = 0x2000a448
DUTY = 0x2000ce08
TICK = 0x2000ce74
DEBUG = 0x20002027
CANCEL = 0x2000cd6d


def bits(value):
	return unpack("<I", pack("<f", value))[0]


def prepare(pair, buffered):
	pair.reset()
	settings.configure(pair)
	reports.configure(pair, buffered)
	pair.write(TABLE + 0x24, TOOLS)
	pair.write(TABLE + 0x21, 255, 1)
	pair.write(CONFIG + 0x64, pack("<ff", 260, 110))
	pair.write(CONFIG + 7, 1, 1)
	pair.write(CONFIG + 0x74, bytes([2, 1]))
	pair.write(0x2000a5d4, 3, 1)
	pair.write(0x20001f50, bits(92.6))
	for i, h in enumerate((FIRST, FIRST + 0x9c, BED)):
		pair.write(TABLE + 4*i, h)
		pair.write(h, bytes([i, 1, i, 1]))
		pair.write(h + 8, pack("<ff", 23, 0))
		pair.write(h + 0x18, bytes([255, 65]))
		pair.write(h + 0x20, bits(3.2))
		if h != BED:
			pair.write(h - 0x18, bits(50.125))
			pair.write(h + 0x60, 211, 1)
	pair.write(TICK, 0xfffffc00)


def bed_targets(pair):
	for enabled, watch, motion in product((0, 1, 2), (0, 1), (0, 1)):
		pair.write(CONFIG + 0x75, enabled, 1)
		pair.write(0x20002024, motion, 1)
		for target in (bits(-100), bits(-0.), 0, bits(15), bits(15)+1, bits(30), bits(30)+1, bits(110),
				bits(111), bits(float("inf")), 0x7fc00000, 0xffc00000, 0x7f800001):
			pair.write(BED + 0x48, 0xfe, 1)
			pair.write(DUTY + 3, 117, 1)
			pair.call("set_bed_target", target, watch)
			if enabled == 1 and (target & 0x7fffffff) > 0x7f800000:
				require(pair.original.read(DUTY + 3, 1) == (0 if motion else 117))


def hotend_targets(pair):
	for count, sensor, watch, mode in product((0, 1, 2), (0, 1), (0, 1), (0, 1, 3)):
		tool = int(count == 2)
		h = FIRST + 0x9c*tool
		pair.write(CONFIG + 0x74, count, 1)
		pair.write(h + 1, sensor, 1)
		pair.write(h + 3, mode, 1)
		pair.write(FIRST + 12, 0)
		for target in (0, bits(15), bits(15)+1, bits(40), bits(40)+1, bits(50)-1, bits(50),
				bits(260), bits(300), bits(-2), 0x7fc00000, 0xffc00000, 0x7f800001):
			pair.write(h + 0x48, 0xfe, 1)
			pair.write(h + 0x61, 0, 1)
			pair.write(0x200020e8, bits(1234.5))
			pair.call("set_hotend_target", target, tool, watch, 0)
			if not count:
				require(not pair.original.events)
	# With another hotend active, stopping the first does not save usage.
	pair.write(FIRST + 0x9c + 12, bits(150))
	pair.write(0x200020e8, bits(100))
	pair.call("set_hotend_target", 0, 0, 0, 0)
	require(not any(e[0] == "store" for e in pair.original.events))


def script(pair, temperatures, step=1001, cancel=0, switch=0):
	indices = dict.fromkeys(pair.machines, 0)

	def service(m, *_):
		i = indices[m]
		require(i < 20, "Wait did not terminate")
		indices[m] += 1
		m.events.append(("service", i, m.read(TICK), m.read(FIRST + 12), m.read(FIRST + 0x9c + 12)))
		m.write(TICK, (m.read(TICK) + step) & 0xffffffff)
		m.write(FIRST + 8, bits(temperatures[min(i, len(temperatures)-1)]))
		m.write(FIRST + 0x9c + 8, bits(200))
		if cancel == i+1:
			m.write(CANCEL, 1, 1)
		if switch == i+1:
			m.write(TABLE + 0x24, TOOLS + 0x9c)

	def move(m, x, y, z, e):
		sp = m.cpu.reg_read(arm.UC_ARM_REG_SP)
		m.events.append(("move", x, y, z, e, *unpack("<4I", m.cpu.mem_read(sp, 16))))

	pair.mock("periodic_service", service)
	pair.mock("probe_move", move)


def waits(pair):
	for debug, target, step in product((0, 8), (0, 29.99, 30, 200), (1000, 1001, 0xffffffff)):
		pair.write(DEBUG, debug, 1)
		pair.write(FIRST + 12, bits(target))
		script(pair, [target-2, target+2, target+1], step)
		pair.call("wait_heater", FIRST)
		count = sum(e[0] == "service" for e in pair.original.events)
		require(count == (3 if not debug and target >= 30 else 0))
		for tools in (0, 1, 2):
			pair.write(CONFIG + 0x74, tools, 1)
			pair.write(FIRST + 12, bits(-target))
			pair.write(FIRST + 0x9c + 12, bits(-200))
			script(pair, [target-3, target], step)
			pair.call("wait_hotends")
			if tools and target:
				require(pair.original.read(FIRST + 12) == bits(target))


def hotend_waits(pair):
	pair.write(DEBUG, 0, 1)
	for start, length, hold, cancel, switch in product((25, 198, 199, 200, 202, 250),
			(0, 3), (-1, 0, 1), (0, 2), (0, 2)):
		pair.write(FIRST + 8, pack("<ff", start, 0))
		pair.write(TABLE + 0x24, TOOLS)
		pair.write(TOOLS + 0x28, pack("<hhh", hold, 150, length))
		pair.write(TICK, 0xfffffc00)
		pair.write(CANCEL, 0, 1)
		temperatures = [240, 201, 202, 200] if start > 200 else [150, 151, 199, 198, 200]
		script(pair, temperatures, 1000, cancel, switch)
		pair.call("set_hotend_target", bits(200), 0, 1, 1, limit=500000)
		moves = [e for e in pair.original.events if e[0] == "move"]
		require(pair.original.read(CANCEL, 1) == 0)
		if moves:
			require(moves[0][1:] == (0, 0, 0, -277 & 0xffffffff, bits(50.125/4), 0, 0, 1))
			if len(moves) == 2:
				require(moves[1][4] == 277)
		if start == 25 and length and not cancel and not switch:
			require(len(moves) == 2)
	for target in (0, 40, 41):
		pair.write(FIRST + 8, bits(0))
		script(pair, [target])
		pair.call("set_hotend_target", bits(target), 0, 1, 1)


def verify(pair):
	with pair.intercept("periodic_service", "probe_move", "nv_read", "nv_write", "buffer_write"):
		for buffered in (False, True):
			for checks in (bed_targets, hotend_targets, waits, hotend_waits):
				prepare(pair, buffered)
				checks(pair)
