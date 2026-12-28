"""Check blocking commands after real startup with changing DMA inputs."""
from struct import pack

from machine import require
import thermal_control_test as h
import thermal_linked_motion_test as link
import thermal_periodic_test as periodic
import thermal_pwm_test as pwm
import thermal_startup_channels_test as boot
import thermal_startup_motion_test as motion
from thermal_linked_waits_test import HOT, ROOM, STARTED, WARM, WATCHDOG
from thermal_targets_test import bits

WARMING = 744


def advance(seq, m, base):
	clock = seq.clocks[m]
	key = "q5_"+motion.IRQS[base]
	if base == motion.SYSTICK:
		motion.interrupt(seq.pair, m, key)
	else:
		link.timer_interrupt(seq.pair, m, key, base)
	clock.advance(m, base)


def capture(m):
	return (m.read(h.TICK), m.read(h.FIRST+8), m.read(h.BED+8), m.read(h.DUTY, 2),
		m.read(h.ERRORS, 1), m.read(h.DEBUG, 1), m.read(h.FIRST+12), m.read(h.BED+12))


def wait(seq, command, samples):
	pair = seq.pair
	previous = seq.clock.count[motion.TIM4]//390
	pending = set()
	gui_poll = set()
	counts = dict.fromkeys(pair.machines, 0)

	def poll(m, *_):
		# The periodic service polls touch before checking the due flag
		# every 100th call and once more after running the controller.
		# The real GUI pump polls the same input a third time.
		if m in gui_poll:
			gui_poll.remove(m)
			return 1
		if m in pending:
			pending.remove(m)
			gui_poll.add(m)
			m.events.append(("control", *capture(m)))
			return 1
		index = counts[m]
		require(index < len(samples), "Unexpected heater wait", command, index, capture(m))
		require(not m.read(periodic.COUNT, 1))
		require(not m.read(periodic.DUE, 1))
		hot, bed = samples[index]
		m.write(pwm.SAMPLES, pack("<4H", hot, 13, bed, 27))
		clock = seq.clocks[m]
		while not m.read(periodic.DUE, 1):
			advance(seq, m, clock.first())
		clock.check(m)
		require(not m.read(pwm.TICKS))
		require(m.read(pwm.FILTERED, 2) == hot and m.read(pwm.FILTERED+2, 2) == bed)
		counts[m] += 1
		pending.add(m)
		return 1

	with pair.intercept("touch_map"):
		pair.mock("touch_map", poll)
		out = seq.dispatch(command)
	seq.sync()
	records = [event[1:] for event in seq.events if event[0] == "control"]
	require(not pending and not gui_poll and counts[seq.m] == counts[pair.rewrite] == len(records))
	require(not seq.m.read(periodic.DUE, 1))
	for i, record in enumerate(records, previous+1):
		require(record[0] == i*390*21109//72000)
	require(seq.events.count(WATCHDOG) == 2*len(records)+out.count(b"T:"))
	return out, records


def ready(pair):
	seq = motion.Sequence(pair, bytes(2048), motion.DELTA)
	require(not seq.cycle(ROOM, ROOM))
	require(seq.m.read(h.TOOLS+0x28, 2) == 1)
	return seq


def targets(pair):
	seq = ready(pair)
	m = seq.m
	require(not seq.dispatch(b"M203 S1"))
	# Enter the one-degree band and then move away. The one-second
	# hold does not restart when the hotend cools below 199 again.
	low, high = (WARMING, ROOM), (HOT, ROOM)
	out, trace = wait(seq, b"M109 S200", [low, high]+[low]*3+[high]*5)
	require(out.startswith(b"TargetExtr0:200\r\n") and out.count(b"T:") == 3)
	require([x[3] for x in trace] == [255, 0, 255, 255, 255]+[0]*5)
	require(trace[0][1] == bits(170) and trace[1][1] == trace[-1][1] and trace[2][1] == bits(170))
	require(m.read(STARTED) == m.read(h.TICK) == 1257)
	require(m.read(h.FIRST+12) == bits(200))
	out, trace = wait(seq, b"M190 S60", [high]*10+[(HOT, WARM)])
	require(out.startswith(b"TargetBed:60\r\n") and out.count(b"T:") == 3)
	require(out.count(b"busy:heating\r\n") == 1 and m.read(periodic.BUSY) == 2058)
	require([x[3] for x in trace] == [0xff00]*10+[0] and m.read(h.TICK) == 2515)
	require(m.read(h.BED+12) == bits(60))

	require(seq.dispatch(b"M104 S170") == b"TargetExtr0:170\r\n")
	require(seq.dispatch(b"M140 S40") == b"TargetBed:40\r\n")
	out, trace = wait(seq, b"M116", [(HOT, WARM), (WARMING, WARM), (WARMING, 3760)])
	require([x[3] for x in trace] == [0, 230, 230])
	require(out == b"T:170.00 /170 B:40.00 /40 B@:0 @:230\r\n")
	require(trace[-1][1:3] == (bits(170), bits(40)) and m.read(h.TICK) == 2858)
	# These requests start inside the skip bands.
	require(wait(seq, b"M109 S171", []) == (b"TargetExtr0:171\r\n", []))
	require(wait(seq, b"M190 S44", []) == (b"TargetBed:44\r\n", []))
	require(m.read(h.TICK) == 2858)


def shutdown(seq, command, samples):
	out, trace = wait(seq, command, samples)
	require(len(trace) == len(samples) and b"Disabling all heaters" in out)
	for i, (_, _, _, duty, errors, debug, hot, bed) in enumerate(trace[:10]):
		require((duty, errors, debug, hot, bed) == (0xffff, i+1, 6, bits(200), bits(60)))
	require(trace[10][4] == 10)
	for _, _, _, duty, _, debug, hot, bed in trace[10:]:
		require((duty, debug, hot, bed) == (0, 14, 0, 0))
	require(seq.m.read(h.MOTION, 1) & 4)
	return trace


def faults(pair):
	seq = ready(pair)
	require(seq.dispatch(b"M104 S200") == b"TargetExtr0:200\r\n")
	trace = shutdown(seq, b"M190 S60", [(WARMING, 4092)]*11)
	require(trace[-1][0] == 1372)
	require(seq.dispatch(b"M105") == b"T:170.00 /0 B:-50.88 /0 B@:0 @:0\r\n")
	require(wait(seq, b"M190 S50", []) == (b"", []))
	require(b"dry run mode" in wait(seq, b"M109 S180", [])[0])
	require(wait(seq, b"M116", []) == (b"", []))

	# M109 continues the original warming test and one-second hold
	# against the new target of zero. It does not record a heating start.
	seq = ready(pair)
	require(seq.dispatch(b"M140 S60") == b"TargetBed:60\r\n")
	trace = shutdown(seq, b"M109 S200", [(4092, ROOM)]*13+[(ROOM, ROOM)]*9)
	require(trace[-1][0] == 2629 and trace[-1][4] == 1 and not seq.m.read(STARTED))
	require(seq.dispatch(b"M105") == b"T:25.00 /0 B:25.00 /0 B@:0 @:0\r\n")

	# M116 instead continues to check the absolute difference. In this
	# stream +1.395 and -1.085 both fail. The next 0.155 reading returns.
	seq = ready(pair)
	require(seq.dispatch(b"M104 S200") == b"TargetExtr0:200\r\n")
	require(seq.dispatch(b"M140 S60") == b"TargetBed:60\r\n")
	tail = [(ROOM, ROOM), (HOT, WARM), (4008, ROOM), (4016, ROOM), (4012, ROOM)]
	trace = shutdown(seq, b"M116", [(4092, ROOM)]*11+tail)
	require(trace[-1][0] == 1943 and trace[-1][4] == 5)
	require(seq.dispatch(b"M105") == b"T:0.16 /0 B:25.00 /0 B@:0 @:0\r\n")
	require(b"working marked defect" in seq.dispatch(b"M109 S200"))


def verify(pair):
	with pair.intercept(*boot.SERVICES):
		targets(pair)
		faults(pair)
