"""Check the first and last simulated heater pulses in an M303 command."""
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_PRIMASK

from machine import REGS, require
from simulated_stop_test import RESET_OUTPUTS, STOP, STOPPED, configured, off, poll, powered
from thermal_board_display_interrupt import run_timers
from thermal_board_incoming import enqueue
from thermal_board_pid import schedule
from thermal_board_test import ROOM, TIM4, ThermalBoard, h, pwm
from thermal_tune_boundary import sets
from uart import USART3

WAIT = b"Error:PID Autotune waiting for temperature samples\r\n"
TARGET = b"Error:PID Autotune target out of range\r\n"
SENSOR = b"Error:PID Autotune sensor out of range\r\n"
READY = STOP+100


def tune(b, channel, target):
	b.send(b"M303 P%d S%d\n" % (channel, target))
	return b.uart[-1]


def inactive(m):
	require(m.read(h.TUNE, 1) == 255 and not m.read(h.DUTY, 2) and not m.read(pwm.LATCH, 2))
	require(not m.read(h.FIRST+12) and not m.read(h.BED+12))


def baseline(sections, entries):
	# A complete command in the previous replacement link. The timer
	# fires as the first temperature read begins, before any conversion.
	for channel in (0, 1):
		with configured(sections, entries, stop_guard=False) as b:
			m = b.m
			reads = []
			power = 255 << (8*channel)
			port, bit = pwm.PORTS[channel]

			def before_read(cpu, pc, width, user):
				reads.append(cpu.reg_read(REGS[0]))
				require(m.read(h.DUTY, 2) == power and not m.read(pwm.LATCH, 2))
				run_timers(b, 1, (ROOM, ROOM))

			b.at(entries["q5_read_temperature"], before_read)
			b.u.ctl_flush_tb()
			out = tune(b, channel, 60 if channel else 150)
			require(out.endswith(b"Error:PID Autotune failed! Temperature too high\r\n"))
			require(reads == [h.BED if channel else h.FIRST])
			require(sets(m) == [("write", port, 4, bit)] and not m.read(h.DUTY, 2))
			require(m.read(pwm.LATCH, 2) == power)
			m.events.clear()
			run_timers(b, 255, (ROOM, ROOM))
			require(m.read(pwm.LATCH, 2) == power and RESET_OUTPUTS[channel] not in m.events)
			run_timers(b, 1, (ROOM, ROOM))
			require(b.clock.count[TIM4] == 257 and RESET_OUTPUTS[channel] in m.events)
			inactive(m)
	return dict(boots=2, first_set=1, first_reset=257)


def readiness(sections, entries):
	for channel in (0, 1):
		limit = 150 if channel else 275
		with configured(sections, entries) as b:
			m = b.m
			for count in (0, 63):
				run_timers(b, count, (ROOM, ROOM))
				require(not m.read(READY, 1) and m.read(pwm.COUNT) == count)
				require(tune(b, channel, 60 if channel else 150).endswith(WAIT))
				require(not sets(m) and not m.read(STOP, 1))
				inactive(m)
			run_timers(b, 1, (ROOM, ROOM))
			require(m.read(READY, 1) == 1 and not m.read(pwm.COUNT))
			for target in (0, 25, limit+1):
				require(tune(b, channel, target).endswith(TARGET))
				require(not sets(m) and not m.read(STOP, 1))
				inactive(m)
			# A complete window can also show that the tool is already
			# too hot, or that the bed exceeds its configured maximum.
			run_timers(b, 192, (ROOM, 744) if channel else (744, ROOM))
			require(b.clock.count[TIM4] == 256)
			out = tune(b, channel, 60 if channel else 100)
			require(out.endswith(SENSOR+STOPPED if channel else TARGET))
			run_timers(b, 1, (ROOM, ROOM))
			require(not sets(m))
			inactive(m)
		# A refused tuning attempt must also clear an earlier full pulse.
		with powered(sections, entries) as b:
			require(tune(b, channel, limit+1).endswith(TARGET))
			require([ev for ev in b.m.events if ev in RESET_OUTPUTS][:2] == RESET_OUTPUTS)
			require(not sets(b.m))
			inactive(b.m)
	return dict(boots=4, early=4, bad_targets=6, hot=2, previous_power=2)


def new_window(sections, entries):
	# A complete filter window can arrive while the start line is in
	# progress. Drive event 256 from a serial write and 257 from the next
	# sensor read. The previous request used the older, colder readings.
	for channel in (0, 1):
		for case in ("fault", "hot", "ready", "repeat", "stop"):
			with configured(sections, entries) as b:
				m = b.m
				value = {"fault": 0, "hot": 1272 if channel else 140}.get(case, ROOM)
				samples = (ROOM, value) if channel else (value, ROOM)
				run_timers(b, 192, (ROOM, ROOM))
				run_timers(b, 63, samples)
				require(b.clock.count[TIM4] == 255 and m.read(pwm.FILTERED) == ROOM*0x10001)
				reads, sent = [], []

				def read(cpu, pc, width, user):
					require(not cpu.reg_read(UC_ARM_REG_PRIMASK))
					reads.append((cpu.reg_read(REGS[0]), m.read(h.DUTY, 2)))
					require(len(reads) <= 5, reads)
					if len(reads) <= 4:
						inactive(m)
					if len(reads) == 3:
						require(b.clock.count[TIM4] == 256 and m.read(pwm.FILTERED+2*channel, 2) == value)
						run_timers(b, 64 if case == "repeat" else 1, samples)
					elif len(reads) == 5:
						require(case == "ready" and m.read(h.DUTY, 2) == 255 << (8*channel))
						enqueue(b, b"M112\n")

				def transmit(cpu, pc, width, user):
					require(not cpu.reg_read(UC_ARM_REG_PRIMASK))
					if len(reads) == 2 and not sent:
						sent.append(cpu.reg_read(REGS[1]))
						inactive(m)
						run_timers(b, 1, samples)
						if case == "stop":
							enqueue(b, b"M112\n")

				b.at(entries["q5_read_temperature"], read)
				b.at(entries["q5_serial_byte"], transmit)
				b.u.ctl_flush_tb()
				b.queue_serial(b"M303 P%d S%d\n" % (channel, 60 if channel else 100))
				reply = poll(b)
				require(sent == [ord("I")] and b"PID Autotune start" in reply)
				require(reads[:2] == [(h.FIRST, 0), (h.BED, 0)])
				require(not b.u.reg_read(UC_ARM_REG_PRIMASK) and not sets(m))
				inactive(m)
				if case == "ready":
					require(len(reads) == 5 and reply.endswith(STOPPED))
				elif case == "stop":
					require(m.read(STOP, 1) and reply.endswith(STOPPED))
				else:
					require(len(reads) == (3 if case == "fault" and not channel else 4))
					end = {"fault": SENSOR+STOPPED, "hot": TARGET, "repeat": WAIT}[case]
					require(reply.endswith(end), case, reply)
					require(bool(m.read(STOP, 1)) == (case == "fault"))
	return dict(boots=10, faults=2, hot=2, started=2, changed_again=2, stopped=2)


def faults(sections, entries):
	for channel in (0, 1):
		with configured(sections, entries) as b:
			m = b.m
			run_timers(b, 64, (ROOM, ROOM))
			reads = []
			power = 255 << (8*channel)

			def sample(cpu, pc, width, user):
				reads.append(cpu.reg_read(REGS[0]))
				require(len(reads) <= 4)
				if len(reads) < 3:
					inactive(m)
				elif len(reads) == 3:
					require(m.read(h.TUNE, 1) == channel and m.read(h.DUTY, 2) == power)
					run_timers(b, 193, (ROOM, ROOM))
					require(m.read(pwm.LATCH, 2) == power and b.clock.count[TIM4] == 257)
					# Fail the other sensor while the tuning output is high.
					bad = (4092, ROOM) if channel else (ROOM, 4092)
					run_timers(b, 62, bad)
					require(m.read(pwm.LATCH, 2) == power and b.clock.count[TIM4] == 319)
					run_timers(b, 1, bad)
					require(m.read(STOP, 1) and not m.read(pwm.LATCH, 2) and not m.read(h.DUTY, 2))
					require([ev for ev in m.events if ev in RESET_OUTPUTS][-2:] == RESET_OUTPUTS)
					run_timers(b, 1, bad)

			pc = entries["q5_read_temperature"]
			hook = b.u.hook_add(UC_HOOK_CODE, sample, None, pc, pc)
			b.u.ctl_flush_tb()
			try:
				require(tune(b, channel, 60 if channel else 150).endswith(SENSOR+STOPPED))
			finally:
				b.u.hook_del(hook)
			# The timer stopped the pulse. No fourth conversion is needed
			# even when the bad sensor is the second one in the pair.
			require(reads == [h.FIRST, h.BED, h.FIRST])
			port, bit = pwm.PORTS[channel]
			require(sets(m) == [("write", port, 4, bit)])
			last = m.events.index(("write", port, 4, bit))
			report = next(i for i, ev in enumerate(m.events) if i > last and ev[:2] == ("write", USART3+4))
			# TIM4 first clears the inactive channel. The interrupt stop,
			# foreground stop and card abort each reset both outputs before
			# the first error byte, even when there is no file to close.
			resets = [ev for ev in m.events[last+1:report] if ev in RESET_OUTPUTS]
			require(resets == [RESET_OUTPUTS[1-channel]]+RESET_OUTPUTS*3, resets)
			inactive(m)
			ThermalBoard.elapsed(b, ROOM, ROOM)
			off(m)
	return dict(boots=2, interrupted=2)


def completed(sections, entries):
	# The existing paired PID schedule supplies elapsed times and runs
	# each full 256-interrupt PWM interval with synthetic input samples.
	for channel in (0, 1):
		with configured(sections, entries) as b:
			ThermalBoard.elapsed(b, ROOM, ROOM)
			trace = schedule(b, channel)
			saved = bytes(b.eeprom)
			b.send(b"M303 S%d P%d R5\n" % (60 if channel else 200, channel))
			out = b.uart[-1]
			require(b"PID Autotune finished" in out and out.count(b" Classic PID") == 3)
			require(trace == [255, 0, 254, 0, 170, 0, 114, 0, 78, 0, 54, 0])
			port, bit = pwm.PORTS[channel]
			require(sets(b.m) == [("write", port, 4, bit)]*6)
			require(bytes(b.eeprom) == saved and not b.m.read(STOP, 1))
			inactive(b.m)
			b.send(b"M105\n")
			require(b.uart[-1].endswith(b"T:194.59 /0 B:55.71 /0 B@:0 @:0\r\n"))
	return dict(boots=2, full_runs=2, pulses=12)
