"""Check serial autotune, EEPROM writes, independent restart and PID output."""
from struct import Struct, pack

from machine import require
import thermal_control_test as h
import thermal_linked_motion_test as link
import thermal_periodic_test as periodic
import thermal_pwm_test as pwm
import thermal_startup_channels_test as boot
import thermal_startup_motion_test as motion
from thermal_startup_waits_test import advance
from thermal_linked_waits_test import ROOM, WATCHDOG
from thermal_targets_test import bits

TRANSACTION = Struct("<BIBI")
HEATERS = (h.FIRST, h.BED)
DWELLS = ((2501, 5001), (1501, 3001))
READINGS = ((400, 3300), (480, 3500))


def packed_timer_events(m, start):
	# A complete simulated autotune has hundreds of thousands of IRQs.
	# Preserve every event in order, compacting only the nested MMIO.
	block = bytearray()
	for action, address, width, value in m.events[start:]:
		require(action in ("read", "write"))
		block.extend(TRANSACTION.pack(action == "write", address, width, value))
	m.events[start:] = [("timers", bytes(block))]


def dwell(seq, m, elapsed, samples, continuous):
	hot, bed = samples
	m.write(pwm.SAMPLES, pack("<4H", hot, 13, bed, 27))
	stop = m.read(h.TICK)+elapsed
	if continuous:
		clock = seq.clocks[m]
		start = len(m.events)
		while clock.count[motion.SYSTICK] < stop:
			advance(seq, m, clock.first())
			if len(m.events)-start > 32768:
				packed_timer_events(m, start)
				start += 1
		packed_timer_events(m, start)
		clock.check(m)
	else:
		# The short run supplies time and one complete PWM period per
		# temperature change. The extended run schedules every timer.
		m.write(h.TICK, stop)
		for _ in range(256):
			link.timer_interrupt(seq.pair, m, "q5_tim4_irq", motion.TIM4)
	require(m.read(h.TICK) == stop)
	require(m.read(pwm.FILTERED, 2) == hot and m.read(pwm.FILTERED+2, 2) == bed)


def image_after(seq):
	# Replay every write against the pre-command EEPROM and compare
	# the resulting bytes with the firmware's internal mirror.
	nv = bytearray(seq.image)
	writes = [e for e in seq.events if e[0] == "store"]
	for _, offset, data in writes:
		nv[offset:offset+len(data)] = data
	require(nv == seq.m.cpu.mem_read(boot.MIRROR, len(nv)))
	require(nv[104] == (sum(nv[:1100])-nv[104]) & 255)
	return bytes(nv), writes


def tune(seq, channel, schedule, save, continuous=False):
	pair, m = seq.pair, seq.m
	counts = dict.fromkeys(pair.machines, 0)
	heater = HEATERS[channel]
	before = bytes(m.cpu.mem_read(heater+0x1c, 12))
	mode = m.read(heater+3, 1)

	def poll(device, *_):
		index = counts[device]
		require(index < len(schedule), "Unexpected PID iteration", channel, index)
		elapsed, samples = schedule[index]
		require(device.read(h.TUNE, 1) == channel)
		duty = device.read(h.DUTY+channel, 1)
		device.events.append(("pid", duty, device.read(h.TICK)))
		dwell(seq, device, elapsed, samples, continuous)
		require(device.read(pwm.LATCH+channel, 1) == duty)
		counts[device] += 1
		return 0

	command = f"M303 S{60 if channel else 200} P{channel} R5".encode()
	with pair.intercept("poll_ui_event"):
		pair.mock("poll_ui_event", poll)
		out = seq.dispatch(command+(b" X1" if save else b""))
	require(counts[m] == counts[pair.rewrite] == len(schedule))
	if continuous:
		seq.sync()
	require(out.startswith(b"Info:PID Autotune start\r\n"))
	require(m.read(h.TUNE, 1) == 255 and not m.read(h.DUTY, 2))
	require(not any(m.read(p+12) for p in HEATERS))
	nv, writes = image_after(seq)
	after = bytes(m.cpu.mem_read(heater+0x1c, 12))
	if save and b"finished" in out:
		# The EEPROM record stores the mode two bytes before Kp.
		offset = 106 if channel else 216
		require(len(writes) == 68 and after != before)
		require(nv[offset] == m.read(heater+3, 1) == 1)
		require(nv[offset+2:offset+14] == after)
	else:
		require(not writes and nv == seq.image and after == before)
		require(m.read(heater+3, 1) == mode)
	return out, nv, after


def start(pair):
	seq = motion.Sequence(pair, bytes(2048), motion.DELTA)
	require(not seq.cycle(ROOM, ROOM))
	return seq


def success(pair, channel, save, continuous=False):
	seq = start(pair)
	schedule = list(zip(DWELLS[channel], READINGS))*6
	out, nv, gains = tune(seq, channel, schedule, save, continuous)
	require(b"PID Autotune finished" in out and out.count(b" Classic PID") == 3)
	require(out.count(b" bias: ") == 5 and out.count(b"T:") == 12)
	duties = [event[1] for event in seq.events if event[0] == "pid"]
	require(duties == [255, 0, 254, 0, 170, 0, 114, 0, 78, 0, 54, 0])
	require(seq.events.count(WATCHDOG) == 25+int(save) and seq.m.read(periodic.DUE, 1))
	require(seq.m.read(h.TICK) == (27126 if channel else 45126))
	if continuous:
		counts = seq.clock.count
		nested = (counts[motion.TIM2]-285, counts[motion.TIM4]-390, counts[motion.SYSTICK]-114)
		require(nested == ((67525, 92133, 27012) if channel else (112521, 153528, 45012)), nested)
	if save:
		require(gains == bytes.fromhex(("8eb034402caf403f15712940", "63ef6340dc84ca3f3e450040")[channel]))
	return nv, gains


def restart(pair, channel, nv, gains):
	seq = motion.Sequence(pair, nv, motion.DELTA)
	m, heater = seq.m, HEATERS[channel]
	require(seq.image == nv and m.read(heater+3, 1) == 1)
	require(m.cpu.mem_read(heater+0x1c, 12) == gains)
	require(not m.read(periodic.DUE, 1) and not m.read(h.DUTY, 2))
	require(seq.dispatch(b"M104 S200") == b"TargetExtr0:200\r\n")
	require(seq.dispatch(b"M140 S60") == b"TargetBed:60\r\n")
	duties = []
	for hot, bed in [READINGS[1], (436, 3428), READINGS[0], READINGS[1], READINGS[1]]:
		require(not seq.cycle(hot, bed))
		duties.append(m.read(h.DUTY+channel, 1))
	require(duties == ([0, 0, 0, 95, 125] if channel else [0, 0, 0, 55, 101]))


def verify_extended(pair):
	with pair.intercept(*boot.SERVICES):
		for channel in (0, 1):
			restart(pair, channel, *success(pair, channel, True, continuous=True))


def failures(pair, channel):
	seq = start(pair)
	out, _, _ = tune(seq, channel, [(DWELLS[channel][0], (0, 0))], True)
	require(b"Temperature too high" in out and b"finished" not in out)
	require(seq.m.read(pwm.LATCH+channel, 1) == 255 and not seq.m.read(periodic.DUE, 1))
	# Both combined ages equal the limit on the first poll. One more
	# millisecond crosses the strict comparison.
	seq = start(pair)
	out, _, _ = tune(seq, channel, [(600000, (ROOM, ROOM)), (1, (ROOM, ROOM))], True)
	require(b"failed! timeout" in out and b"finished" not in out)
	require(seq.m.read(h.TICK) == 600115 and seq.m.read(pwm.LATCH+channel, 1) == 255)
	# If the first sample is already high, there is no UI poll.
	seq = motion.Sequence(pair, bytes(2048), motion.DELTA)
	require(not seq.cycle(0, 0))
	out, _, _ = tune(seq, channel, [], True)
	require(b"Temperature too high" in out and seq.m.read(h.TICK) == 114)


def verify(pair):
	with pair.intercept(*boot.SERVICES):
		for channel in (0, 1):
			restart(pair, channel, *success(pair, channel, True))
			success(pair, channel, False)
			failures(pair, channel)
