"""Stop a simulated Q5 with active PWM, a blocked handler or an open job."""
from contextlib import ExitStack, contextmanager

from unicorn import UC_HOOK_CODE

from board_link import TIM2
from card_job_test import ControlPanel, Services
from cold_start import PROFILE, profile_volume
from machine import REGS, require
from sd_blocks import LOCKS, VOLUME
from sd_files import FILE
from sd_position import ACTIVE, OFFSET
from sd_reopen import STATUS
from thermal_board_incoming import PENDING, SLOT, enqueue, queued
from thermal_board_test import IRQS, ROOM, SYSTICK, ThermalBoard, bits, h, link, pwm
from thermal_tune_boundary import sets
from uart import USART3

STOP = 0x2000ff80
STOPPED = b"Error:Stopped. Reset required\r\n"
RESET_OUTPUTS = [("write", port+4, 4, bit) for port, bit in pwm.PORTS[:2]]
WAITS = (b"M109 S200", b"M190 S60", b"M116", b"M226 P0 S1", b"M303 P0 S150",
	b"M99 X1 S5", b"G4 P3000", b"M400")
PROFILE_DATA = (PROFILE+b">EXT0_STEPS_PER_MM 367\n"
	b">MAX_EXTRUDER_TEMP 275\n>MAX_HEATED_BED_TEMP 150\n")


@contextmanager
def configured(sections, entries, job=b"M105\nM104 S130\nM114\n", *, stop_guard=True):
	volume, _ = profile_volume(sections, entries, 1024, PROFILE_DATA, job=(b"1:/PRINT.GCO", job))
	b = Services(sections, entries, bytes(2048), True)
	m = b.m
	with ExitStack() as stack:
		b.connect(stack, ControlPanel(sections, entries), volume, dict(volume.blocks), False)
		b.start(0x5c)
		if stop_guard:
			require(not m.read(STOP, 4) and not m.read(STOP+100, 1))
		yield b
		b.check()


@contextmanager
def powered(sections, entries, tool=ROOM, job=b"M105\nM104 S130\nM114\n"):
	with configured(sections, entries, job) as b:
		m = b.m
		b.send(b"M104 S200\n")
		b.send(b"M140 S60\n")
		for _ in range(2):
			ThermalBoard.elapsed(b, tool, ROOM)
		require(m.read(h.FIRST+12) == bits(200) and m.read(h.BED+12) == bits(60))
		require(m.read(h.DUTY, 2) == m.read(pwm.LATCH, 2) == 0xffff)
		require(sets(m)[-2:] == [("write", port, 4, bit) for port, bit in pwm.PORTS[:2]])
		yield b


def poll(b):
	b.respond()
	b.run_to_poll(b.resume)
	return b.uart[-1]


def off(m, handled=True):
	require(m.read(STOP, 2) == (0x101 if handled else 1))
	require(not m.read(h.DUTY, 2) and not m.read(pwm.LATCH, 2))
	require(not m.read(h.FIRST+12) and not m.read(h.BED+12))
	require(not sets(m) and not any(link.pulses(m.events)))
	if handled:
		require(not m.read(link.motor.COUNT) and m.read(h.TUNE, 1) == 255)
		require(not m.read(FILE+ACTIVE, 1) and not m.read(STATUS, 1))
		require(not m.read(FILE) and not m.read(LOCKS))


def immediate(m):
	# A zero in SRAM is insufficient. The first pair of reset writes
	# must reach both simulated output registers inside the RX interrupt.
	off(m, False)
	require([e for e in m.events if e in RESET_OUTPUTS] == RESET_OUTPUTS)


def blocked(sections, entries):
	for line in WAITS:
		with powered(sections, entries) as b:
			m = b.m
			command = int(line.split()[0][1:])
			field = SLOT + (8 if line.startswith(b"G") else 6)
			if command == 400:
				b.queue_serial(b"G1 X1 F600\n")
				poll(b)
				require(m.read(link.motor.COUNT))
			interrupts = []
			pending = (b"M112:" if command == 4 else b"M112\n")+b"M105\nG1 E0.1 F600\n"

			def receive(cpu, pc, width, data):
				if interrupts or not m.read(PENDING, 1) or m.read(field, 2) != command:
					return
				if command == 303 and m.read(h.TUNE, 1) == 255:
					# The preflight reads must precede the first duty request.
					require(not m.read(h.DUTY, 2) and not m.read(pwm.LATCH, 2))
					return
				require(not queued(m) and m.read(pwm.LATCH, 2) == (0 if command == 303 else 0xffff))
				require(m.read(h.TUNE, 1) == (0 if command == 303 else 255))
				interrupts.append(pc)
				m.events.clear()
				enqueue(b, pending)
				immediate(m)
				require(queued(m) == len(pending))

			# The handler must be running. Do not write its arguments,
			# receive queue or return registers from the host.
			pc = entries["q5_read_temperature" if command == 303 else "q5_periodic_service"]
			hook = b.u.hook_add(UC_HOOK_CODE, receive, None, pc, pc)
			b.u.ctl_flush_tb()
			try:
				b.queue_serial(line+b"\n")
				out = poll(b)
			finally:
				b.u.hook_del(hook)
			require(interrupts == [pc] and pending in out and out.endswith(STOPPED))
			require(queued(m) == len(pending))
			off(m)
			for suffix in (b"ok 0\r\n", b"T:25.00 /0 B:25.00 /0 B@:0 @:0\r\n", STOPPED):
				m.events.clear()
				require(poll(b).endswith(suffix))
				off(m)
			require(not queued(m))
	return dict(waits=len(WAITS), interrupted_lines=3*len(WAITS))


def in_motion(sections, entries):
	with powered(sections, entries, 680) as b:
		m = b.m
		b.send(b"M83\n")
		b.queue_serial(b"G1 E1 F600\n")
		poll(b)
		for _ in range(800):
			base = b.clock.first()
			if base != SYSTICK:
				m.write(base+16, 1, 2)
			b.interrupt(IRQS[base])
			b.clock.advance(m, base)
			if base == TIM2 and link.pulses(m.events)[-1] >= 10:
				break
		require(link.pulses(m.events) == (0, 0, 0, 10) and m.read(link.motor.COUNT))
		require(m.read(pwm.LATCH, 2) == 0xffff)
		b.queue_serial(b"N7 M112*0\n")
		immediate(m)
		# Timer requests arrive before the foreground can drop the move.
		for _ in range(32):
			m.write(TIM2+16, 1, 2)
			b.interrupt("tim2_irq")
		off(m, False)
		require(m.read(link.motor.COUNT))
		out = poll(b)
		require(STOPPED in out and b"Wrong checksum" in out)
		off(m)
		ThermalBoard.elapsed(b, 680, ROOM)
		off(m)
		for line in (b"M999", b"M104 S120", b"M140 S55", b"M32 PRINT.GCO", b"G1 E0.1 F600"):
			b.send(line+b"\n")
			require(b.uart[-1].endswith(STOPPED))
			off(m)
		b.send(b"M114\n")
		require(b.uart[-1].endswith(b"Error:Position unknown after stop\r\n") and b"X:" not in b.uart[-1])
		b.send(b"M115\n")
		require(b"FIRMWARE_NAME:" in b.uart[-1])
		b.send(b"M105\n")
		require(b.uart[-1].endswith(b"T:175.20 /0 B:25.00 /0 B@:0 @:0\r\n"))
		off(m)
	return dict(steps_before=10, pending_irqs=32, steps_after=0)


def serial_input(sections, entries):
	with powered(sections, entries) as b:
		m = b.m
		b.queue_serial(b"M105\n"*19)
		require(queued(m) == 95)
		enqueue(b, b"M112\n")
		require(queued(m) == 95)
		immediate(m)
		require(STOPPED in poll(b))
		off(m)
	with powered(sections, entries) as b:
		m = b.m
		m.events.clear()
		for value in (b"M117 M112\n", b"M1120\n", b";M112\n", b"M105 ; M81:M112:\n", b"M810\n", b" n14 m 081 ;tail"):
			enqueue(b, value)
			require(not m.read(STOP, 1) and m.read(pwm.LATCH, 2) == 0xffff)
		enqueue(b, b"\r")
		immediate(m)
		require(STOPPED in poll(b))
		off(m)
	return dict(full_queue=95, ignored=5, complete_line=1)


def previous_fault(sections, entries):
	# Keep the old 11-pass control on a separate link without the
	# per-window check. It still exercises the final error latch.
	stopped_files(sections, entries, ("previous",))
	return dict(paused=1, control_passes=11)


def files(sections, entries):
	stopped_files(sections, entries, ("serial", "fatal", "file", "sensor"))
	return dict(active=3, paused=1, closed=4)


def stopped_files(sections, entries, sources):
	from thermal_board_display_interrupt import run_timers
	for source in sources:
		with powered(sections, entries, job=b"M112\nM104 S130\n") as b:
			m = b.m
			b.send(b"M32 PRINT.GCO\n")
			require(m.read(FILE) == m.read(LOCKS) == VOLUME)
			require(m.read(FILE+ACTIVE, 1) and not m.read(FILE+OFFSET))
			m.events.clear()
			closed = []

			def close(cpu, pc, width, data):
				if cpu.reg_read(REGS[0]) == FILE:
					# File I/O can block. Require zero targets, requests
					# and latched outputs before the first close attempt.
					require(m.read(STOP, 2) == 0x101)
					require(not m.read(h.DUTY, 2) and not m.read(pwm.LATCH, 2))
					require(not m.read(h.FIRST+12) and not m.read(h.BED+12))
					require(not m.read(link.motor.COUNT))
					closed.append(pc)

			b.at(entries["q5_file_close"], close)
			b.u.ctl_flush_tb()
			if source == "serial":
				b.queue_serial(b"M81\n")
				immediate(m)
				require(m.read(FILE) == VOLUME and m.read(FILE+ACTIVE, 1))
			elif source == "fatal":
				b.queue_serial(b"M999 S1\n")
				require(not m.read(STOP, 1) and m.read(h.DUTY, 2) == 0xffff)
			elif source == "sensor":
				b.send(b"M25\n")
				require(m.read(STATUS, 1) == 2 and m.read(pwm.COUNT) == 12)
				require(b.uart[-1] == b"M25\nok 0\r\n")
				m.events.clear()
				run_timers(b, 51, (4092, ROOM))
				require(not m.read(STOP, 1) and m.read(pwm.LATCH, 2) == 0xffff)
				run_timers(b, 1, (4092, ROOM))
				require(m.read(pwm.FILTERED, 2) == 4058 and not closed)
				immediate(m)
				require(m.read(FILE) == VOLUME and m.read(STATUS, 1) == 2)
			elif source == "previous":
				b.send(b"M25\n")
				require(m.read(STATUS, 1) == 2)
				for _ in range(10):
					ThermalBoard.elapsed(b, 4092, ROOM)
					require(not m.read(STOP, 1))
				require(m.read(pwm.LATCH, 2) == 0xffff)
				ThermalBoard.elapsed(b, 4092, ROOM)
				require(b"Disabling all heaters" in b.uart[-1])
				# Earlier PWM writes in this interval precede the bad reading.
				enabled = sets(m)
				last = max(i for i, ev in enumerate(m.events) if ev in enabled)
				first_report = next(i for i, ev in enumerate(m.events) if ev[:2] == ("write", USART3+4))
				require([ev for ev in m.events[last+1:first_report] if ev in RESET_OUTPUTS][-2:] == RESET_OUTPUTS)
				m.events.clear()
				off(m, False)
			out = poll(b)
			require(STOPPED in out, source, out)
			require(closed == [entries["q5_file_close"]])
			require(not b.visits["q5_relative_move"])
			if source == "fatal":
				require(b"Testing fatal error" in out)
			off(m)
			require(m.read(FILE+OFFSET) == (5 if source == "file" else 0))
			if source == "sensor":
				require(out == b"Error:Heater sensor out of range\r\n"+STOPPED)
				for _ in range(11):
					ThermalBoard.elapsed(b, 4092, ROOM)
					off(m)
				require(closed == [entries["q5_file_close"]])
			ThermalBoard.elapsed(b, ROOM, ROOM)
			off(m)
			b.send(b"M105\n")
			require(b.uart[-1].endswith(b" /0 B:25.00 /0 B@:0 @:0\r\n"))
			off(m)
