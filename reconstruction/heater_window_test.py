"""Exercise a complete ADC window while the normal heater control is waiting."""
from machine import require
from simulated_stop_test import RESET_OUTPUTS, STOP, STOPPED, configured, off, poll
from thermal_board_display_interrupt import run_timers
from thermal_board_test import ROOM, TIM4, ThermalBoard, h, pwm
from thermal_tune_boundary import sets

GOOD = (ROOM, ROOM)
START = (b"M104 S200\n", b"M140 S60\n")
ALARM = b"Error:Heater sensor out of range\r\n"+STOPPED


def feed(b, channel, value):
	# A constant ADC input can only produce a multiple of four. Mix two
	# adjacent levels to exercise the exact integer counts at the limits.
	require(b.m.read(pwm.COUNT) == 0)
	level, extra = divmod(value, 4)
	for length, sample in ((16*extra, 4*(level+1)), (64-16*extra, 4*level)):
		if length:
			run_timers(b, length, (ROOM, sample) if channel else (sample, ROOM))
	require(b.m.read(pwm.FILTERED+2*channel, 2) == value)


def tripped(b):
	m = b.m
	off(m, False)
	require([e for e in m.events if e in RESET_OUTPUTS][-2:] == RESET_OUTPUTS)
	# Replace the error with good samples before the next control pass.
	# Neither the first phase nor a whole later cycle may set a pin.
	m.events.clear()
	run_timers(b, 257, GOOD)
	off(m, False)
	require(poll(b) == ALARM, b.uart[-1])
	off(m)
	b.send(b"M104 S200\n")
	require(b.uart[-1].endswith(STOPPED))
	off(m)


def edges(sections, entries):
	# The generated profile limits are 275 and 150 degrees C. The mapped
	# type 1 conversion admits both endpoints. These expected counts are
	# independent of the runtime search in the C build.
	for channel, minimum in enumerate((131, 1067)):
		for value in (minimum-1, minimum, 4044, 4045):
			with configured(sections, entries) as b:
				m = b.m
				b.send(START[channel])
				ThermalBoard.elapsed(b, *GOOD)
				power = 255 << (8*channel)
				require(b.clock.count[TIM4] == 390 and m.read(h.DUTY, 2) == power)
				run_timers(b, 58, GOOD)
				m.events.clear()
				feed(b, channel, value)
				require(b.clock.count[TIM4] == 512 and not sets(m))
				if value < minimum or value > 4044:
					tripped(b)
				else:
					require(not m.read(STOP, 1) and m.read(h.DUTY, 2) == power)
					run_timers(b, 1, GOOD)
					port, mask = pwm.PORTS[channel]
					require(sets(m) == [("write", port, 4, mask)] and m.read(pwm.LATCH, 2) == power)
					b.send(b"M112\n")
					off(m)
	return dict(boots=8, accepted=4, refused=4)


def intervals(sections, entries):
	for channel, command in enumerate(START):
		for period in ("first", "before", "active", "other"):
			with configured(sections, entries) as b:
				m = b.m
				b.send(command)
				if period == "first":
					# A low reading used to request full power on pass one.
					feed(b, channel, 4092)
					require(b.clock.count[TIM4] == 64)
				else:
					ThermalBoard.elapsed(b, *GOOD)
					start = 448 if period == "before" else 576
					run_timers(b, start-390, GOOD)
					expect = 0 if period == "before" else 255 << (8*channel)
					require(m.read(pwm.LATCH, 2) == expect)
					if expect:
						port, mask = pwm.PORTS[channel]
						require(sets(m) == [("write", port, 4, mask)])
					m.events.clear()
					feed(b, 1-channel if period == "other" else channel, 0)
					require(b.clock.count[TIM4] == start+64)
				tripped(b)
	return dict(boots=8, early=2, before_pulse=2, active=2, other_sensor=2)
