"""Check PID autotune, including every duty change and reported coefficient."""
from itertools import product
from struct import pack, unpack

from machine import require
import reports
import thermal_control_test as tc
from thermal_sensor_test import CHANNELS, FILTERED


def bits(value):
	return unpack("<I", pack("<f", value))[0]


def run(pair, steps, tools=1, bed=1, channel=0, cycles=5, save=1, target=180,
		limit=237, start=25, buffered=True, initial=0xfffffd00, analog=False):
	tc.setup(pair, tools, bed, buffered)
	pair.write(tc.TABLE + 0x24, tc.TOOLS)
	pair.write(tc.CONFIG + 7, 1, 1)
	pair.write(tc.TICK, initial)
	h = pair.original.read(tc.TABLE + 4*channel)
	if not h:
		# With no configured channels the caller can still supply an object.
		h = tc.FIRST
		tc.heater(pair, h, channel, start, 0)
	pair.write(h + 3, 3, 1)
	pair.write(h + 8, tc.f(start))
	pair.write(h + 0x28, limit, 1)
	if analog:
		pair.write(h + 1, bytes([1, 0]))
		pair.write(CHANNELS, 1, 1)
		pair.write(FILTERED, 3900, 2)
	before = bytes(pair.original.cpu.mem_read(h + 0x1c, 12))
	pointers = dict.fromkeys(pair.machines, 0)

	def poll(m, *_):
		index = pointers[m]
		require(index < len(steps), "Unexpected extra iteration", channel, cycles, index)
		m.events.append(("poll", index, m.read(tc.DUTY + channel, 1), m.read(tc.TUNE, 1)))
		elapsed, temperature = steps[index]
		m.write(tc.TICK, (m.read(tc.TICK) + elapsed) & 0xffffffff)
		if analog:
			m.write(FILTERED, temperature, 2)
		else:
			m.write(h+8, tc.f(temperature))
		pointers[m] += 1

	def store(m, reset, *_):
		m.events.append(("save", reset, m.read(h + 3, 1), m.read(tc.TUNE, 1),
			m.read(tc.DUTY + channel, 1), bytes(m.cpu.mem_read(h + 0x1c, 12))))

	pair.mock("touch_map", lambda m, *_: m.events.append(("touch",)))
	pair.mock("gui_pump", lambda m, *_: m.events.append(("gui",)) or 1)
	pair.mock("poll_ui_event", poll)
	pair.mock("settings_store", store)
	pair.call("pid_autotune", h, bits(target), channel, cycles, save, limit=12000000)
	m = pair.original
	out = reports.output(m)
	events = [e for e in m.events if e[0] == "poll"]
	saved = [e for e in m.events if e[0] == "save"]
	after = bytes(m.cpu.mem_read(h + 0x1c, 12))
	require(m.read(tc.TUNE, 1) == 255 and b"PID Autotune start" in out)
	for i in range(tools + bed):
		require(m.read(tc.DUTY + i, 1) == 0 and m.read(m.read(tc.TABLE + 4*i) + 12) == 0)
	if not tools and not bed:
		# Invalid direct call. No configured heater is visited by cleanup.
		require(m.read(tc.DUTY, 1) == limit)
	if channel < tools:
		for i in {0, channel}:
			fan = tc.TOOLS + 0x9c*i + 0x90
			require(m.read(fan+1, 1) == m.read(fan, 1))
	if events:
		require(events[0][2] == limit and all(e[3] == channel for e in events))
	if b"finished" in out and save:
		require(saved == [("save", 0, 1, 255, 0, after)] and after != before)
	else:
		require(not saved and after == before and m.read(h+3, 1) == 3)
	return out, events, unpack("<3f", after)


def success(pair):
	# A complete period needs one overshoot and one undershoot. The
	# first three periods report no coefficients. Period four does.
	for tools, bed, channel in ((1, 0, 0), (1, 1, 1), (2, 1, 1), (0, 1, 0)):
		target = 195 if channel < tools else 65
		for cycles, save in ((-2, 1), (5, 0), (6, 1), (20, 1), (30, 0)):
			count = max(5, min(20, cycles)) + 1
			steps = [(5001, target+5.25), (5001, target-5.25)] * count
			out, events, gains = run(pair, steps, tools, bed, channel, cycles, save, target)
			require(b"PID Autotune finished" in out and len(events) == 2*count)
			require(out.count(b" Classic PID") == count-3 and out.count(b" bias: ") == count-1)
			if save:
				require(all(v > 0 for v in gains))
	for tool, limit, more_heat in product((False, True), (35, 40, 100, 254, 255), (False, True)):
		heating, cooling = (31000, 5010) if more_heat else (2650, 27000)
		steps = [(heating, 106.125), (500, 108.625), (cooling, 98.75), (500, 95.125)]*6
		out, events, _ = run(pair, steps, channel=int(not tool), target=100, limit=limit)
		require(b"finished" in out and len(events) == len(steps)-1)
	# Exact delay thresholds hold the output until one more tick arrives.
	for channel, buffered in product((0, 1), (False, True)):
		hot, cold = (2500, 5000) if channel == 0 else (1500, 3000)
		steps = [(hot, 101), (1, 100), (1, 101), (cold, 99), (1, 100), (1, 99)]*6
		out, events, _ = run(pair, steps, channel=channel, target=100, buffered=buffered)
		require(b"finished" in out and len(events) == 36)
		require([e[2] for e in events[:6]] == [237, 237, 237, 0, 0, 0])
	for tools, bed in ((3, 1), (4, 0), (6, 1), (6, 0)):
		steps = [(3000, 183.5), (6000, 175.25)]*6
		out, _, _ = run(pair, steps, tools, bed, channel=tools-1, save=2)
		require(b"finished" in out)
	# Real conversion from simulated filtered readings across a 30 C target.
	for channel in (0, 1):
		steps = [(6001, 3800), (7000, 3900)]*6
		out, events, gains = run(pair, steps, channel=channel, target=30, analog=True)
		require(b"finished" in out and len(events) == 12 and all(v > 0 for v in gains))
		out, events, _ = run(pair, [(6001, 0)], channel=channel, target=30, analog=True)
		require(b"Temperature too high" in out and len(events) == 1)


def failure(pair):
	for tools, bed in product(range(7), (0, 1)):
		for buffered in (False, True):
			over = [(1000, 220), (1, 220.001)]
			out, events, _ = run(pair, over, tools, bed, buffered=buffered)
			require(len(events) == 2 and b"Temperature too high" in out and b"T:" not in out)
			out, events, _ = run(pair, [(600000, 120), (1, 121)], tools, bed, buffered=buffered)
			require(len(events) == 2 and b"failed! timeout" in out)
			require((b"T:" in out) == bool(tools))
	for start in (220.001, float("inf")):
		out, events, _ = run(pair, [], start=start)
		require(not events and b"Temperature too high" in out)
	for high in (180, float("nan"), -10):
		out, events, _ = run(pair, [(1001, high), (600000, high)])
		require(b"timeout" in out and len(events) == 2)
	# A long interval first resets the cool timer. The timeout uses the
	# sum of the two ages and therefore no longer occurs at 600001.
	out, events, _ = run(pair, [(600001, 182), (299999, 185), (1, 181)])
	require(b"timeout" in out and len(events) == 3)


def verify(pair):
	with pair.intercept("buffer_write", "touch_map", "gui_pump", "poll_ui_event", "settings_store"):
		hooks = [(m, m.trace_writes(address, size)) for m in pair.machines
			for address, size in ((tc.DUTY, 8), (tc.TUNE, 1))]
		try:
			for m in pair.machines:
				m.cpu.ctl_flush_tb()
			failure(pair)
			success(pair)
		finally:
			for m, hook in hooks:
				m.cpu.hook_del(hook)
			for m in pair.machines:
				m.cpu.ctl_flush_tb()
