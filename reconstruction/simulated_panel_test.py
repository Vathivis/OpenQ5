"""Run one guarded ARM application with generated media, touch, serial and timer inputs."""
from collections import Counter
from contextlib import contextmanager, ExitStack

from cold_job_test import JOB, TEMPERATURE, progress
from cold_start import Panel, outputs_off, profile_volume
from display_leveling import PAGE
from display_print_test import PRINT
from inspection_panel_test import BUTTON, CARDS, FAILED, KEYS, OK, PanelBoard, prompt
from machine import REGS, require
from sd_blocks import LOCKS, VOLUME, VOLUMES
from sd_command_service import SELECTED
from sd_files import FILE, POSITION
from sd_main_loop import WRITING
from sd_position import ACTIVE, MOUNTED, OFFSET, RECORD
from sd_provider_record_errors import ERROR
from sd_record_service import MAIN_RECORD, record
from sd_reopen import STATUS
from sd_scan import LINE
from service_coverage import OPERATIONS
from simulated_board_test import DONE, IDLE, MOVE, OPTIONS, PREFIX, Simulator, interrupt_finish
from simulated_stop_test import PROFILE_DATA, RESET_OUTPUTS, STOP, STOPPED, off
from thermal_board_display_interrupt import run_timers
from thermal_board_test import ROOM, ThermalBoard, h, link, pwm

PANEL_OPTIONS = dict(OPTIONS, simulated_panel=True)
LIST = b"Begin file list\r\nQ5.CFG\r\nrobin_nano_config.txt\r\nPRINT.GCO\r\n"
END_LIST = b"End file list\r\n"
COLD_REPORT = b"T:0.00 /0 B:0.00 /0 B@:0 @:0\r\n"
HOT_REPORT = b"T:175.20 /200 B:25.00 /60 B@:255 @:255\r\n"
STOP_BUTTON = (118, 180)


class PrintPanel(Simulator, PanelBoard):
	def stop(self, u, pc, width, stage):
		if u.reg_read(REGS[0]) == MAIN_RECORD:
			self.records.append(record(self.m, MAIN_RECORD, False, pc))
			return
		super().stop(u, pc, width, stage)

	def update(self):
		self.check()
		require(self.routed == self.interrupts+Counter(sdio_irq=len(self.served)))
		self.screen.apply(self.m.events)


@contextmanager
def power(sections, entries, data, card):
	clusters, fill = card
	volume, _ = profile_volume(sections, entries, clusters, PROFILE_DATA, job=(JOB, data))
	b = PrintPanel(sections, entries, bytes(2048))
	m = b.m
	b.records = []
	b.operations = Counter()

	def observe(cpu, pc, width, name):
		b.operations[name] += 1

	with ExitStack() as stack:
		b.connect(stack, Panel(KEYS), volume, dict(volume.blocks), False)
		stack.enter_context(b.watch_memory(fill))
		# Count execution of each exported function, including startup.
		# These hooks never change arguments, results or the program counter.
		for name in OPERATIONS.values():
			b.at(b.names[name] & ~1, observe, name)
		b.u.ctl_flush_tb()
		b.start(fill)
		require(b.checked and b.stages == [1, 2, 3, 4])
		require(m.read(PAGE, 1) == 1 and m.read(FILE+MOUNTED, 1))
		b.display()
		b.message(IDLE)
		outputs_off(b)
		yield b
		b.check()
		require(b.routed == b.interrupts+Counter(sdio_irq=len(b.served)))
		# Only successful card reads transfer data from the host into ARM memory.
		reads = sum(not write and not error for write, _, _, error in b.disk.transfers)
		require(b.host_writes["sdio"] == reads and not b.calls)
		ready(b)
		outputs_off(b)


def send(b, command, suffix=b""):
	b.send_line(command, suffix)
	b.update()


def ready(b):
	m = b.m
	require(not m.read(FILE) and not m.read(FILE+ACTIVE, 1))
	require(not m.read(LOCKS) and not m.read(LOCKS+12) and not m.read(WRITING, 1))
	require(not m.read(PRINT+5, 1) and not m.read(STATUS, 1))


def completed(b):
	require(b.cycle() == DONE)
	b.update()
	b.button(b"DONE")
	outputs_off(b)
	ready(b)
	require(b.eeprom[0x44c] == b.m.read(RECORD, 1) == 0xa9)
	b.touch(BUTTON, 1)
	b.message(IDLE)


def serial_jobs(b):
	m = b.m
	send(b, b"M20", LIST+END_LIST)
	send(b, b"M28 RUN.GCO")
	require(m.read(WRITING, 1) == 1 and m.read(FILE) == m.read(LOCKS) == VOLUME)
	for offset in (5, 10):
		send(b, b"M105")
		require(m.read(POSITION) == offset)
	send(b, b"M29")
	require(b.records == [0, 0, 1])
	ready(b)
	send(b, b"M22")
	require(not m.read(VOLUMES+4))
	send(b, b"M21")
	send(b, b"M20", LIST+b"RUN.GCO\r\n"+END_LIST)
	send(b, b"M23 RUN.GCO", b" Size:10\r\nFile selected\r\n")
	send(b, b"M24")
	b.button(b"PAUSE")
	require(b.cycle() == COLD_REPORT)
	b.update()
	send(b, b"M25")
	b.button(b"RESUME")
	send(b, b"M27", b"SD printing byte 5/10\r\n")
	require(m.read(FILE+OFFSET) == m.read(POSITION) == 5 and not m.read(PRINT+5, 1))
	send(b, b"M24")
	b.button(b"PAUSE")
	require(b.cycle() == COLD_REPORT)
	b.update()
	completed(b)
	send(b, b"M32 RUN.GCO")
	require(m.read(FILE+OFFSET) == m.read(POSITION) == 0)
	for offset in (5, 10):
		require(b.cycle() == COLD_REPORT)
		b.update()
		require(m.read(FILE+OFFSET) == m.read(POSITION) == offset)
	completed(b)
	send(b, b"M30 RUN.GCO")
	send(b, b"M22")
	send(b, b"M21")
	send(b, b"M20", LIST+END_LIST)
	ready(b)


def serial_names(sections, entries):
	# A shorter name is a real file. A split at a space or the drive
	# colon must never select, overwrite or delete the shorter file.
	for card in CARDS:
		with power(sections, entries, b"M105\n", card) as b:
			m = b.m
			for name in (b"BENCH", b"1"):
				send(b, b"M28 "+name)
				send(b, b"M105")
				send(b, b"M29")
			send(b, b"M23 Bench cube.gcode", FAILED)
			send(b, b"M32 Bench cube.gcode", FAILED)
			send(b, b"M30 Bench cube.gcode", FAILED)
			ready(b)
			send(b, b"M28 Bench cube.gcode")
			send(b, b"M105")
			send(b, b"M105")
			send(b, b"M29")
			send(b, b"M22")
			send(b, b"M21")
			send(b, b"M23 Bench cube.gcode   ;comment", b" Size:10\r\nFile selected\r\n")
			require(m.string(SELECTED) == b"1:/Bench cube.gcode")
			send(b, b"M24")
			for _ in range(2):
				require(b.cycle() == COLD_REPORT)
				b.update()
			completed(b)
			send(b, b"m32 1:/Bench cube.gcode")
			require(m.string(SELECTED) == b"1:/Bench cube.gcode")
			for _ in range(2):
				require(b.cycle() == COLD_REPORT)
				b.update()
			completed(b)
			send(b, b"M30 1:/Bench cube.gcode")
			send(b, b"M22")
			send(b, b"M21")
			send(b, b"M23 Bench cube.gcode", FAILED)
			for name in (b"BENCH", b"1"):
				send(b, b"M23 "+name, b" Size:5\r\nFile selected\r\n")
				require(m.string(SELECTED) == b"1:/"+name)
			# A colon outside a file argument is still a separator.
			pair = b"M105:M105\n"
			queue = b.queue_serial(pair)
			b.respond()
			b.run_to_poll(b.resume)
			b.advance()
			require(b.uart[-1] == pair+b"ok 0\r\n"+TEMPERATURE)
			require((m.read(queue+96)-m.read(queue+100)) % 96 == 5)
			require(b.cycle() == b"ok 0\r\n"+TEMPERATURE)
			require(m.read(queue+96) == m.read(queue+100))
			# The original expansion of a full line writes into last_line.
			for number, command, suffix in (
					(1, b"M23 "+b"x"*87, FAILED),
					(2, b"M23 1:/PRINT.GCO", b" Size:5\r\nFile selected\r\n"),
					(3, b"M22", b"")):
				data = b"N%d "%number+command+b"\n"
				b.send(data)
				b.update()
				require(b.uart[-1] == data+b"ok %d\r\n"%number+suffix)
				require(m.read(LINE+96) == m.read(LINE+100) == number)
			ready(b)
	return dict(boots=len(CARDS), jobs=2*len(CARDS), protected_files=2*len(CARDS))


def start_panel_job(b):
	m = b.m
	prompt(b, JOB)
	b.touch(OK, 3)
	require(b.opens[-1] == (JOB, 1) and m.read(PRINT+5, 1))
	b.button(b"PAUSE")
	progress(b, 0, 1)
	for reply in (b"TargetExtr0:200\r\n", b"TargetBed:60\r\n"):
		require(b.cycle() == reply, b.uart[-1])
		b.update()
	for _ in range(2):
		ThermalBoard.elapsed(b, 680, ROOM)
		b.update()
	progress(b, len(PREFIX), 1)
	require(b.uart[-1] == HOT_REPORT and m.read(h.DUTY, 2) == m.read(pwm.LATCH, 2) == 0xffff)


def workflow(sections, entries):
	reached = set()
	for card in CARDS:
		with power(sections, entries, PREFIX+MOVE, card) as b:
			serial_jobs(b)
			start_panel_job(b)
			require(not b.cycle() and b.m.read(link.motor.COUNT))
			progress(b, len(PREFIX+MOVE), 1)
			require(b.motion() == (0, 0, 0, 36))
			completed(b)
			require(b.operations.keys() == set(OPERATIONS.values()), b.operations)
			require(b.operations["openq5_begin_record"] == b.operations["openq5_end_record"] == 1)
			require(b.operations["openq5_write_record"] == 2 and b.operations["openq5_abort_print"] == 3)
			reached.update(b.visits)
	return dict(boots=len(CARDS), operations_per_boot=len(OPERATIONS), completed=3*len(CARDS),
		steps=36*len(CARDS), reached=len(reached))


def controls(sections, entries):
	with power(sections, entries, PREFIX+b"M105\n"*22, CARDS[1]) as b:
		start_panel_job(b)
		m = b.m
		b.touch(BUTTON, 3)
		at = m.read(FILE+OFFSET)
		require(at == len(PREFIX)+4*len(b"M105\n"))
		# Release posts the pause. The next foreground pass accepts it.
		b.sample(None)
		progress(b, at, 2)
		require(not m.read(PRINT+5, 1))
		b.button(b"RESUME")
		b.touch(BUTTON, 3)
		progress(b, at, 2)
		b.sample(None)
		progress(b, at+5, 1)
		require(m.read(PRINT+5, 1) and b.uart[-1] == HOT_REPORT)
		b.button(b"PAUSE")
		# Stop takes effect on contact. It does not wait for release.
		b.sample(STOP_BUTTON)
		require(not m.read(STOP, 1))
		b.sample(STOP_BUTTON)
		require(b.uart[-1].endswith(STOPPED) and all(event in m.events for event in RESET_OUTPUTS))
		off(m)
		b.button(b"STOPPED")
		b.sample(None)
		b.touch(BUTTON, 3)
		b.button(b"STOPPED")
		send(b, b"M32 PRINT.GCO", STOPPED)
		off(m)
	return dict(boots=1, paused_at=at, resumed_at=at+5, stopped=1)


def rejected_uploads(sections, entries):
	for index, (paused, interrupt) in enumerate(((False, False), (True, False), (True, True))):
		with power(sections, entries, PREFIX+MOVE, CARDS[index]) as b:
			m = b.m
			send(b, b"M32 PRINT.GCO")
			if paused:
				send(b, b"M25")
			b.button(b"RESUME" if paused else b"PAUSE")
			snapshot = dict(b.disk.blocks)
			send(b, b"M28 RUN.GCO", FAILED)
			for command in (b"M104 S177", b"M140 S60", b"G1 E0.1 F600"):
				send(b, command, ERROR)
				progress(b, 0, 2 if paused else 1)
				require(not m.read(link.motor.COUNT) and m.read(WRITING, 1))
				outputs_off(b)
			if not interrupt:
				send(b, b"M29", ERROR)
				require(b.records == [0, 0, 0, 1] and not m.read(WRITING, 1))
				send(b, b"M27", b"SD printing byte 0/41\r\n")
			# The emergency interrupt must work even before the refused stream ends.
			b.send(b"M112\n")
			b.update()
			require(STOPPED in b.uart[-1] and snapshot == b.disk.blocks)
			b.button(b"STOPPED")
			off(m)
			require(not m.read(WRITING, 1))
	return dict(boots=3, refused=3, discarded=9, interrupted=1)


def interrupted_completion(sections, entries):
	cases = (("openq5_panel_finish", "serial"), ("openq5_drop_heater_outputs", "tool"))
	for name, source in cases:
		with power(sections, entries, PREFIX, CARDS[0]) as b:
			start_panel_job(b)
			m = b.m
			if source == "tool":
				# Touch sampling has already supplied 24 valid readings.
				# The mixed window remains valid. The next window trips.
				require(m.read(pwm.COUNT) == 24)
				run_timers(b, 40, (0, ROOM))
				require(m.read(pwm.FILTERED, 2) == 255 and not m.read(STOP, 1))
			before = m.read(RECORD, 1), b.eeprom[0x44c]
			interrupt_finish(b, name, source)
			b.update()
			require(b.uart[-1].endswith(STOPPED) and b"Done" not in b.uart[-1])
			require(not b.visits["q5_fat_unlink"] and (m.read(RECORD, 1), b.eeprom[0x44c]) == before)
			b.button(b"STOPPED")
			off(m)
	return dict(boots=2, sensor=1, serial=1, completed=0)


TESTS = dict(workflow=workflow, serial_names=serial_names, controls=controls, rejected_uploads=rejected_uploads,
	interrupted_completion=interrupted_completion)
