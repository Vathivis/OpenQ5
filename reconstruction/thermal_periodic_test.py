"""Check timeouts, motion waits, display wake and thermal service ordering."""
from itertools import product
from struct import pack

from machine import require
import reports
import settings
import thermal_control_test as tc
from thermal_sensor_test import CHANNELS, FILTERED

PENDING = 0x20000ce0
LAST_ACTIVE = 0x20000cc4
TIMEOUT = 0x20000cc8
BUSY = 0x20002890
COUNT = 0x20001cd9
REPORTS = 0x200028b5
AUTO = 0x2000ce85
DUE = 0x2000ce86
WAKE = 0x2000ce88
SLEEP = 0x2000a41a
DELAY = 0x2000a41c
ELAPSED = 0x2000cbd4
ASLEEP = 0x2000cbad
DEPTH = 0x2000c1f2
FLAG = 0x2000202b
DISPLAY = ("gui_init", "text_encoding_default", "menu_defaults", "menu_clear", "menu_back")
SERVICES = DISPLAY + ("touch_map", "gui_pump", "refresh_screen", "transfer_poll")


def setup(pair, tools=1, bed=1, buffered=True):
	tc.setup(pair, tools, bed, buffered)
	settings.configure(pair)
	pair.write(tc.TABLE + 0x24, tc.TOOLS)
	pair.write(tc.CONFIG+7, 1, 1)
	pair.write(tc.DERIVED+0x30, tools + bed, 1)
	pair.write(tc.CONFIG+0xf9, bytes([0, 1, 2]))
	for i in range(tools):
		pair.write(tc.TOOLS + 0x9c*i + 0x14, bytes([29 if not i else 255, 1]))

	def record(name):
		def invoke(m, *_):
			m.events.append((name, m.read(DEPTH, 1), m.read(DUE, 1), m.read(REPORTS, 1)))
			return 1
		return invoke

	for name in SERVICES:
		pair.mock(name, record(name))


def helpers(pair):
	for buffered in (False, True):
		setup(pair, buffered=buffered)
		for state, interval, elapsed in product((0, 1, 2, 3, 4, -1), (0, 1000, 0xffffffff),
				(0, 1, 999, 1000, 1001, 0xffffffff)):
			now = 163
			last = (now - elapsed) & 0xffffffff
			pair.write(tc.TICK, now)
			pair.write(BUSY, pack("<II", last, interval))
			pair.call("report_busy", state)
			m = pair.original
			out = reports.output(m)
			sent = bool(state and interval and elapsed >= interval)
			require(bool(out) == sent)
			if sent:
				text = {2: b"paused for user interaction", 3: b"heating"}.get(state, b"processing")
				require(out.startswith(b"busy:" + text))
			require(m.read(BUSY) == (now if sent or not state or not interval else last))
	for level in (0, 1, 99, 254, 255):
		pair.write(DEPTH, level, 1)
		pair.call("wake_display")
		require([e[0] for e in pair.original.events] == [*DISPLAY, "write"])
		require(pair.original.events[-1] == ("write", 0x40011410, 4, 8192))
		require(pair.original.events[-2][1] == (level+1) & 255)
		pair.write(FLAG, level, 1)
		pair.call("clear_service_flag")
		require(not pair.original.read(FLAG, 1))


def periodic(pair):
	setup(pair)
	for sleep, wake, elapsed, delay, count in product((0, 1, 2), (0, 1, 2), (0, 99, 100, 101, 501),
			(0, 100), (0, 98, 99, 100, 199, 255)):
		pair.write(SLEEP, sleep, 1)
		pair.write(WAKE, wake, 1)
		pair.write(DELAY, delay)
		pair.write(ELAPSED, elapsed)
		pair.write(COUNT, count, 1)
		pair.write(ASLEEP, 0, 1)
		pair.write(FLAG, 255, 1)
		pair.call("periodic_service")
		m = pair.original
		touch = (count + 1) & 255
		require(m.read(COUNT, 1) == (touch-100 if touch >= 100 else touch))
		require(m.read(FLAG, 1) == 0)
		dim = sleep == 1 and elapsed >= delay
		resume = sleep == 1 and wake == 1
		require(m.read(ELAPSED) == (elapsed-delay if dim else elapsed))
		require(m.read(ASLEEP, 1) == int(dim and not resume))
		require(m.read(WAKE, 1) == (0 if resume else wake))
		expected = (["write"] if dim else []) + ([*DISPLAY, "write"] if resume else [])
		if touch >= 100:
			expected.append("touch_map")
		require([e[0] for e in m.events] == expected)
	for due, auto, count, touch in product((0, 1, 255), (0, 1), (0, 1, 2, 5, 255), (0, 99, 255)):
		setup(pair)
		pair.write(AUTO, auto, 1)
		pair.write(DUE, due, 1)
		pair.write(REPORTS, count, 1)
		pair.write(COUNT, touch, 1)
		pair.call("periodic_service")
		m = pair.original
		require(not m.read(DUE, 1))
		next_count = count if not due else 5 if count == 1 else (count - 1) & 255
		require(m.read(REPORTS, 1) == next_count)
		require((b"T:" in reports.output(m)) == bool(due and count == 1 and auto))
		if due:
			require([e[0] for e in m.events[-3:]] == ["touch_map", "gui_pump", "transfer_poll"])
			require(m.read(tc.DUTY, 1) == 237)


def movement(pair):
	def receive(m, *_):
		n = m.read(PENDING)
		require(0 < n <= 8)
		m.events.append(("receive", n))
		m.write(PENDING, n-1)
		m.write(tc.TICK, (m.read(tc.TICK)+500) & 0xffffffff)
		m.write(DUE, n % 2, 1)
		m.write(WAKE, int(n == 2), 1)
		m.write(FLAG, 1, 1)

	for n, auto, sleep, count in product((0, 1, 2, 8), (0, 1), (0, 1), (0, 1, 3)):
		setup(pair)
		pair.mock("receive_commands", receive)
		pair.write(PENDING, n)
		pair.write(AUTO, auto, 1)
		pair.write(SLEEP, sleep, 1)
		pair.write(DELAY, 20)
		pair.write(ELAPSED, 50)
		pair.write(REPORTS, count, 1)
		pair.write(COUNT, 98, 1)
		pair.write(tc.TICK, 0xfffffc00)
		pair.write(BUSY, pack("<II", 0xfffffc00, 1000))
		pair.call("wait_motion", limit=1500000)
		m = pair.original
		require(not m.read(PENDING) and not m.read(FLAG, 1))
		require(sum(e[0] == "receive" for e in m.events) == n)
		require(reports.output(m).count(b"busy:processing") == n//2)
		if n:
			require(m.events[-1] == ("write", 0x40003000, 4, 0xaaaa))


def idle(pair):
	for tools, bed, elapsed, timeout, pending, flags in product((0, 1, 2), (0, 1),
			(999, 1000, 1001, 0xffffffff), (0, 1000), (0, 1), (0, 4, 8)):
		setup(pair, tools, bed)
		pair.write(tc.TICK, 100)
		pair.write(PENDING, pending)
		last = (100 - elapsed) & 0xffffffff
		pair.write(LAST_ACTIVE, last)
		pair.write(TIMEOUT, timeout)
		pair.write(tc.MOTION+4, flags & 4, 1)
		pair.write(tc.MOTION+1, 64 | (flags & 8), 1)
		pair.call("idle_service", limit=500000)
		m = pair.original
		if pending or flags & 4:
			require(m.read(LAST_ACTIVE) == 100)
		else:
			expired = bool(timeout and elapsed > timeout)
			require(bool(m.read(tc.MOTION+1, 1) & 8) == expired)
			require(m.read(LAST_ACTIVE) == last)
			if expired and not flags & 8:
				require(m.read(tc.MOTION, 1) & 1)
				for i in range(tools + bed):
					require(m.read(m.read(tc.TABLE + 4*i) + 12) == 0)
				pair.call("idle_service")
				require(not m.events)


def thermal_wait(pair):
	# Real service inside real waits. Only the transfer callback advances
	# time, posts the next timer event and supplies a filtered ADC sample.
	def advance(m, *_):
		m.events.append(("sample", m.read(tc.FIRST+8), m.read(tc.DUTY, 1)))
		m.write(FILTERED, 3800, 2)
		m.write(DUE, 1, 1)
		m.write(tc.TICK, (m.read(tc.TICK) + 1001) & 0xffffffff)

	for suspend in (False, True):
		setup(pair, 1, 0)
		pair.write(tc.TICK, 0xffffff80)
		pair.write(CHANNELS, 1, 1)
		pair.write(tc.FIRST+1, 1, 1)
		pair.write(tc.FIRST+12, tc.f(36))
		pair.write(FILTERED, 3900, 2)
		pair.write(DUE, 1, 1)
		pair.write(REPORTS, 5, 1)
		pair.mock("transfer_poll", advance)
		if suspend:
			pair.call("suspend_extruders")
			pair.call("wait_hotends")
		else:
			pair.call("wait_heater", tc.FIRST)
		m = pair.original
		samples = [e for e in m.events if e[0] == "sample"]
		require(len(samples) == 2 and samples[0][1] != samples[1][1])
		require(m.read(tc.FIRST+12) == int.from_bytes(tc.f(36), "little"))
		require(b"T:" in reports.output(m))
		pair.write(TIMEOUT, 1)
		pair.write(LAST_ACTIVE, 0)
		pair.call("idle_service")
		require(not m.read(tc.FIRST+12) and m.read(tc.MOTION+1, 1) & 8)
		pair.call("periodic_service")
		require(m.read(tc.DUTY, 1) == 0)


def verify(pair):
	with pair.intercept(*SERVICES, "receive_commands", "buffer_write", "nv_read", "nv_write"):
		helpers(pair)
		periodic(pair)
		movement(pair)
		idle(pair)
		thermal_wait(pair)
