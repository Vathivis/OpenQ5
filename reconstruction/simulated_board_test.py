# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Run generated jobs from reset on the independent Cortex-M3 simulator only."""
from argparse import ArgumentParser
from collections import Counter
from contextlib import contextmanager, ExitStack
from pathlib import Path
from struct import unpack
import sys

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_PRIMASK

sys.path.insert(1, str(Path(__file__).resolve().parents[1]))

import build
from board_link import TIM2
from cold_job_test import JOB, READ_ERRORS, progress
from cold_start import GUARDS, PROFILE, ColdBoard, Panel, outputs_off, profile_volume, rejected
from display_leveling import PAGE
from display_network_linked import PanelPixels
from inspection_mount_test import ChangeCard
from inspection_panel_test import CARDS, PanelBoard
from machine import REGS, require
from sd_blocks import LOCKS, VOLUME, VOLUMES
from sd_board_irq import END
from sd_files import FILE
from sd_init import Card, command_list
from sd_position import ACTIVE, MOUNTED, OFFSET, RECORD
from sd_power import TIMEOUT
from simulated_stop_test import PROFILE_DATA, RESET_OUTPUTS, STOP, STOPPED, immediate, off, poll
from startup_service_test import StartupTrace
from thermal_board_display_interrupt import run_timers
from thermal_board_incoming import enqueue, queued
from thermal_board_test import IRQS, ROOM, SYSTICK, ThermalBoard, bits, h, link, pwm

OPTIONS = dict(**GUARDS, panel_temperatures=True, stop_guard=True,
	guard_selection=True, check_samples=True, simulated_board=True)
PREFIX = b"M104 S200\nM140 S60\nM83\nM105\n"
MOVE = b"G1 E0.1 F600\n"
CROSSING = PREFIX+b";"+b"."*480+b"\n"
DONE = b"Done printing file\r\nmks Done\r\n"
IDLE = b"OPENQ5 - SIMULATOR"
RUNNING = b"SIMULATOR - RUNNING"
PAUSED = b"SIMULATOR - PAUSED"
HALT = b"STOPPED - RESET"


class Simulator(StartupTrace, ColdBoard):
	guard = True

	def display(self):
		font = self.m.read(0x2000cb2c)
		table = unpack("<IIIHHBBB", self.u.mem_read(self.m.read(font+24), 19))
		require(table[1:] == (0, 0, 32, 126, 5, 6, 1))
		self.glyphs = tuple(bytes(self.u.mem_read(table[0]+7*i, 7)) for i in range(95))
		require(len(set(self.glyphs)) == 95)
		self.screen = PanelPixels()

	def message(self, label):
		require(self.m.read(PAGE, 1) == 1)
		self.screen.apply(self.m.events)
		PanelBoard.text(self, 10, 210, label)

	def cycle(self):
		self.m.events.clear()
		return poll(self)

	def send_line(self, line, reply=b""):
		self.send(line+b"\n")
		require(self.uart[-1] == line+b"\nok 0\r\n"+reply, line, self.uart[-1])

	def motion(self, stop_at=None):
		m = self.m
		for _ in range(800):
			base = self.clock.first()
			if base != SYSTICK:
				m.write(base+16, 1, 2)
			self.interrupt(IRQS[base])
			self.clock.advance(m, base)
			if base != TIM2:
				continue
			if stop_at is None and not m.read(link.motor.COUNT):
				break
			if stop_at is not None and link.pulses(m.events)[-1] >= stop_at:
				break
		else:
			raise AssertionError("Move failed to reach the expected timer event")
		return link.pulses(m.events)


@contextmanager
def power(sections, entries, data, card=CARDS[0], *, volume=None):
	clusters, fill = card
	if volume is None:
		volume, _ = profile_volume(sections, entries, clusters, PROFILE_DATA, job=(JOB, data))
	b = Simulator(sections, entries, bytes(2048))
	m = b.m
	with ExitStack() as stack:
		b.connect(stack, Panel(), volume, dict(volume.blocks), False)
		stack.enter_context(b.watch_memory(fill))
		b.start(fill)
		require(b.checked and b.stages == [1, 2, 3, 4])
		require(m.read(VOLUMES+4) == VOLUME and m.read(FILE+MOUNTED, 1))
		require(m.read(h.CONFIG+0x60) == bits(175) and not m.read(STOP, 1))
		outputs_off(b)
		b.display()
		b.message(IDLE)
		b.job = data
		b.closes = []

		def close(cpu, pc, width, data):
			if cpu.reg_read(REGS[0]) != FILE:
				return
			# Check the actual register writes before the first FAT close.
			require(not m.read(link.motor.COUNT) and not m.read(h.DUTY, 2) and not m.read(pwm.LATCH, 2))
			require(not m.read(h.FIRST+12) and not m.read(h.BED+12))
			require(all(event in m.events for event in RESET_OUTPUTS))
			b.closes.append(m.read(FILE+OFFSET))

		b.at(entries["q5_file_close"], close)
		b.u.ctl_flush_tb()
		yield b
		b.check()
		require(b.routed == b.interrupts+Counter(sdio_irq=len(b.served)))
		require(b.host_writes["sdio"] == b.served.count(END) and not b.calls)
		require(not m.read(FILE) and not m.read(LOCKS) and not m.read(FILE+ACTIVE, 1))
		require(not any(b.visits["q5_menu_"+page] for page in ("03", "06")))
		outputs_off(b)


def start(b, tool=680, select=False):
	m = b.m
	if select:
		b.send_line(b"M23 PRINT.GCO", b" Size:"+str(len(b.job)).encode()+b"\r\nFile selected\r\n")
		progress(b, 0, 0)
		b.send_line(b"M24")
	else:
		b.send_line(b"M32 PRINT.GCO")
	b.message(RUNNING)
	progress(b, 0, 1)
	require(b.cycle() == b"TargetExtr0:200\r\n")
	require(b.cycle() == b"TargetBed:60\r\n")
	require(m.read(h.FIRST+12) == bits(200) and m.read(h.BED+12) == bits(60))
	# Each timer request also advances the foreground by one line.
	for _ in range(2):
		ThermalBoard.elapsed(b, tool, ROOM)
	current = b"175.20" if tool == 680 else b"174.88"
	require(b.uart[-1] == b"T:"+current+b" /200 B:25.00 /60 B@:255 @:255\r\n", b.uart[-1])
	require(m.read(h.DUTY, 2) == m.read(pwm.LATCH, 2) == 0xffff)
	progress(b, len(PREFIX), 1)
	m.events.clear()


def finish(b, at):
	m = b.m
	require(b.cycle() == DONE, b.uart[-1])
	require(not m.read(STOP, 1) and b.eeprom[0x44c] == 0xa9 and b.closes[-1] == at)
	progress(b, at, 0, opened=False)
	outputs_off(b)
	b.message(IDLE)
	ThermalBoard.elapsed(b, ROOM, ROOM)
	outputs_off(b)
	require(DONE not in b.uart[-1])


def jobs(sections, entries):
	reached = set()
	for i, card in enumerate(CARDS):
		prefix = CROSSING if i == 1 else PREFIX
		data = prefix+(MOVE.rstrip() if i == 2 else MOVE)
		with power(sections, entries, data, card) as b:
			m = b.m
			start(b, select=i == 1)
			b.send_line(b"M25")
			b.message(PAUSED)
			progress(b, len(PREFIX), 2)
			require(not b.cycle())
			progress(b, len(PREFIX), 2)
			b.send_line(b"M24")
			b.message(RUNNING)
			progress(b, len(PREFIX), 1)
			b.send_line(b"M24", b"Error:SD request failed\r\n")
			progress(b, len(PREFIX), 1)
			require(not b.cycle() and m.read(link.motor.COUNT))
			progress(b, len(data), 1)
			# EOF must wait for the queue without losing the open reader.
			require(not b.cycle() and not b.closes and m.read(link.motor.COUNT))
			progress(b, len(data), 1)
			require(b.motion() == (0, 0, 0, 36))
			finish(b, len(data))
			# Run the same job from a fresh file handle at the lower
			# temperature. A rounded screen label must not permit motion.
			start(b, tool=684)
			require(not b.cycle() and not m.read(link.motor.COUNT))
			require(b.motion() == (0, 0, 0, 0))
			finish(b, len(data))
			require(b.closes == [len(data)]*2)
			reached.update(b.visits)
	return dict(boots=3, completed=6, paused=3, steps=108, below_limit_steps=0, reached=len(reached))


def stopped(b, at, consumed=0):
	m = b.m
	off(m)
	b.message(HALT)
	progress(b, at, 0, opened=False, consumed=consumed)
	require(b.closes == [at] and DONE not in b.uart[-1])
	reads, opens = len(b.served), list(b.opens)
	for command in (b"M104 S200", b"M32 PRINT.GCO", b"G1 E0.1 F600"):
		b.send_line(command, STOPPED)
		off(m)
	b.send_line(b"M105", b"T:175.20 /0 B:25.00 /0 B@:0 @:0\r\n")
	off(m)
	require(len(b.served) == reads and b.opens == opens and b.closes == [at])


def interrupt_finish(b, name, source):
	"""Interrupt a real call during the last poll, then continue at the saved PC."""
	m = b.m
	samples = (0, ROOM) if source == "tool" else (680, 0)
	if source != "serial":
		# Schedule the out-of-range reading on the last sample of this window.
		run_timers(b, 63-m.read(pwm.COUNT), samples)
		require(not m.read(STOP, 1))
	target = b.names[name] & ~1

	def pause(cpu, pc, width, user):
		# Let the first instruction run once. Resuming at the entry would
		# make the close observer see two calls instead of one.
		if pc != target:
			cpu.emu_stop()

	m.events.clear()
	b.respond()
	b.paused = False
	hook = b.u.hook_add(UC_HOOK_CODE, pause, None, target, target+4)
	b.u.ctl_flush_tb()
	try:
		b.u.emu_start(b.resume, 0, **b.limits)
	finally:
		b.u.hook_del(hook)
		b.u.ctl_flush_tb()
	pc = b.u.reg_read(UC_ARM_REG_PC)
	require(target < pc <= target+4 and not b.u.reg_read(UC_ARM_REG_PRIMASK), name, pc)
	expected = 0xffff if name == "openq5_drop_heater_outputs" else 0
	require(m.read(h.DUTY, 2) == m.read(pwm.LATCH, 2) == expected)
	require(bool(m.read(FILE)) == (name not in ("q5_home_message", "openq5_panel_finish")))
	if source == "serial":
		enqueue(b, b"M112\n")
	else:
		run_timers(b, 1, samples)
	off(m, False)
	b.run_to_poll(pc | 1)


def finish_stops(sections, entries):
	release = "openq5_drop_heater_outputs"
	cases = ((release, "tool"), (release, "bed"), (release, "serial"),
		("q5_file_close", "serial"), ("q5_home_message", "serial"))
	for name, source in cases:
		with power(sections, entries, PREFIX) as b:
			start(b)
			m = b.m
			before = m.read(RECORD, 1), b.eeprom[0x44c]
			require(before == (0, 0) and not b.visits["q5_fat_unlink"])
			interrupt_finish(b, name, source)
			prefix = b"M112\n" if source == "serial" else b"Error:Heater sensor out of range\r\n"
			require(b.uart[-1] == prefix+STOPPED, name, source, b.uart[-1])
			off(m)
			b.message(HALT)
			progress(b, len(PREFIX), 0, opened=False)
			if source == "serial":
				require(queued(m) == 5 and b.cycle() == b"ok 0\r\n" and not queued(m))
			b.send_line(b"M32 PRINT.GCO", STOPPED)
			off(m)
			require(b.closes == [len(PREFIX)] and not b.visits["q5_fat_unlink"])
			require((m.read(RECORD, 1), b.eeprom[0x44c]) == before)
	return dict(boots=len(cases), sensor=2, serial=3, completed=0, unlinked=0)


def stops(sections, entries):
	for source in ("serial", "sensor", "file", "release", "paused_release"):
		suffix = b"M112\n" if source == "file" else MOVE
		with power(sections, entries, PREFIX+suffix+b"M104 S239\n") as b:
			start(b)
			m = b.m
			at = len(PREFIX)
			if source in ("sensor", "paused_release"):
				b.send_line(b"M25")
				b.message(PAUSED)
				progress(b, at, 2)
			if source == "serial":
				require(not b.cycle())
				at += len(MOVE)
				require(b.motion(10) == (0, 0, 0, 10) and m.read(link.motor.COUNT))
				b.queue_serial(b"M112\n")
				immediate(m)
				for _ in range(32):
					m.write(TIM2+16, 1, 2)
					b.interrupt("tim2_irq")
				off(m, False)
				require(m.read(link.motor.COUNT) and not b.closes)
				require(STOPPED in poll(b))
			elif source == "sensor":
				m.events.clear()
				require(m.read(pwm.COUNT) == 12)
				run_timers(b, 51, (0, ROOM))
				require(not m.read(STOP, 1) and m.read(pwm.LATCH, 2) == 0xffff)
				run_timers(b, 1, (0, ROOM))
				require(m.read(pwm.FILTERED, 2) == 127 and not b.closes)
				immediate(m)
				progress(b, at, 2)
				require(poll(b) == b"Error:Heater sensor out of range\r\n"+STOPPED)
			elif source == "file":
				at += len(suffix)
				require(b.cycle() == STOPPED)
			else:
				b.send_line(b"M22", STOPPED)
				require(not m.read(VOLUMES+4) and not m.read(FILE+MOUNTED, 1))
			stopped(b, at)
	return dict(boots=5, steps_before=10, pending_irqs=32, steps_after=0, closed=5)


def read_errors(sections, entries):
	require(len(CROSSING) == 510)
	for flag in (*READ_ERRORS, None):
		data = CROSSING+MOVE if flag else PREFIX+b"G1 E\xff F600\n"
		with power(sections, entries, data+b"M104 S239\n") as b:
			start(b)
			reads, opens = len(b.served), list(b.opens)
			if flag:
				b.failure = reads
				b.fault = flag
			require(b.cycle() == b"Error:SD read failed\r\n"+STOPPED)
			require(b.opens == opens and not b.visits["q5_relative_move"])
			if flag:
				require(len(b.served) == reads+1 and b.served[-1] == flag and b.disk.transfers[-1][3])
				stopped(b, 512)
			else:
				require(len(b.served) == reads)
				stopped(b, len(PREFIX)+4, consumed=1)
	return dict(boots=5, read_errors=len(READ_ERRORS), sentinel=1, retried=0)


def short_chain(sections, entries):
	# A directory size is larger than the storage chain, even though
	# every physical read succeeds. No transfer or return is injected.
	for card in CARDS:
		for newline in (False, True):
			tail = b"M105"+b"\n"*newline
			data = PREFIX+b";"+b"."*(510-len(PREFIX)-len(tail))+b"\n"+tail
			require(len(data) == 512)
			volume, profile = profile_volume(sections, entries, card[0], PROFILE_DATA, job=(JOB, data))
			require(volume.blocks[volume.data+profile-1] == data)
			require(volume.blocks[volume.first] == volume.blocks[volume.first+volume.width])
			root = bytearray(volume.blocks[volume.root])
			offset = root.index(b"PRINT   GCO")
			require(offset % 32 == 0 and int.from_bytes(root[offset+28:offset+32], "little") == 512)
			root[offset+28:offset+32] = (516).to_bytes(4, "little")
			volume.blocks[volume.root] = bytes(root)
			with power(sections, entries, data, card, volume=volume) as b:
				start(b)
				opens, before = list(b.opens), b.visits.copy()
				if newline:
					require(b.cycle() == b"T:175.20 /200 B:25.00 /60 B@:255 @:255\r\n", b.uart[-1])
					progress(b, 512, 1)
				require(b.cycle() == b"Error:SD read failed\r\n"+STOPPED, b.uart[-1])
				require(b.opens == opens and b.visits["q5_file_seek"] == before["q5_file_seek"])
				require(b.visits["q5_dispatch_m"]-before["q5_dispatch_m"] == int(newline))
				require(all(flag == END for flag in b.served))
				stopped(b, 512)
	return dict(boots=6, dispatched=3, partial_dropped=3, retried=0)


class MountFailure(Simulator, ChangeCard):
	def identify(self, u, pc, width, data):
		if self.boundary is not None and self.removed:
			# CMD0 requires no response. All three commands which
			# expect a reply time out after the profile reader closes.
			card = Card(cold=False)
			card.reset()
			card.cmd(8, 0x1aa, flags=TIMEOUT, check=False)
			card.reset()
			card.cmd(55, flags=TIMEOUT)
			card.reset(0xf0f0f0f0)
			card.reset()
			card.cmd(1, 0xc0ff8000, flags=TIMEOUT, check=False)
			self.identification = card
			self.mark = len(self.m.events)
		super().identify(u, pc, width, data)


def mount_errors(sections, entries):
	volume, _ = profile_volume(sections, entries, 1024, PROFILE_DATA, job=(JOB, PREFIX+MOVE))
	invalid, _ = profile_volume(sections, entries, 1024, PROFILE_DATA)
	invalid.blocks[0] = bytes(512)
	for mode in ("identification", "timeout", "signature"):
		b = MountFailure(sections, entries, bytes(2048), medium=invalid, absent=mode == "timeout")
		b.removed = mode == "identification"
		m = b.m
		with ExitStack() as stack:
			b.connect(stack, Panel(), volume, dict(volume.blocks), False)
			stack.enter_context(b.watch_memory(0x5c))
			b.start(0x5c)
			require(b.checked and b.stages == [1, 2, 3, 4])
			require(b.uart[-1].endswith(b"Error:SD startup mount failed\r\n"))
			require(m.read(STOP, 2) == 1 and not m.read(FILE+MOUNTED, 1) and not m.read(VOLUMES+4))
			require(b.timeouts == int(mode == "timeout"))
			require(len(b.disk.transfers)-b.boundary == int(mode == "signature"))
			if b.removed:
				# Check actual SDIO writes. The disk wrapper must not
				# report success and try CMD16 after identification fails.
				actual = command_list(e for e in m.events[b.mark:] if e[0] == "write")
				require(actual == b.identification.commands and actual[-1] == (1, 0xc0ff8000), actual)
			outputs_off(b)
			b.display()
			require(b.cycle() == STOPPED, b.uart[-1])
			off(m)
			b.message(b"SD ERROR - RESET")
			reads, opens = len(b.served), list(b.opens)
			for command in (b"M999", b"M32 PRINT.GCO", b"M104 S200", b"M140 S60", b"G1 E0.1 F600"):
				b.send_line(command, STOPPED)
				off(m)
			ThermalBoard.elapsed(b, ROOM, ROOM)
			b.send_line(b"M105", b"T:25.00 /0 B:25.00 /0 B@:0 @:0\r\n")
			off(m)
			require(b.opens == opens and len(b.served) == reads)
			b.check()
			require(b.routed == b.interrupts+Counter(sdio_irq=len(b.served)))
	return dict(boots=3, resets_required=3, refused=15, reports=3)


def refusals(sections, entries):
	settings = [*OPTIONS, "panel_guards", "display_fields", "staged_settings", "reject_uploads"]
	cases = [{k: False} for k in settings if k != "simulated_board"]
	cases.extend(({"cold_start": True}, {"inspect_job": True}, {"inspection_panel": True}))
	for change in cases:
		try:
			build.link_test(None, {}, application=True, provider=build.SERVICE_MAIN, **{**OPTIONS, **change})
		except ValueError:
			continue
		raise AssertionError("Simulator accepted incompatible options", change)
	invalid = (
		(None, 0, 9), (PROFILE, 0, 9), (PROFILE_DATA+b">NUM_EXTRUDER 2\n", 0, 9),
		(PROFILE_DATA+b">EXT0_TEMPSENSOR_TYPE 50\n", 0, 7),
		(PROFILE_DATA+b">cfg_hardware_test_enable 1\n", 0, 8),
		(PROFILE_DATA, 0xa7, 10), (PROFILE_DATA, 0xa8, 10),
	)
	for case in invalid:
		rejected(sections, entries, *case)
	return dict(guards=len(cases), rejected=len(invalid))


TESTS = dict(jobs=jobs, stops=stops, finish_stops=finish_stops, read_errors=read_errors, short_chain=short_chain,
	mount_errors=mount_errors, refusals=refusals)


def main():
	parser = ArgumentParser(description=__doc__)
	parser.add_argument("--panel", action="store_true", help="Run the independent touchscreen and serial workflow")
	panel = parser.parse_args().panel
	if panel:
		from simulated_panel_test import PANEL_OPTIONS as options, TESTS as tests
	else:
		from simulated_eof_test import verify as completion_boundary
		options, tests = OPTIONS, dict(TESTS, completion_boundary=completion_boundary)
	build.OUT = Path("build/reconstruction") / ("print_panel" if panel else "board_simulation")
	archive, owners = build.compile_sources()
	sections, entries, imports = build.link_test(archive, owners, application=True,
		provider=build.SERVICE_MAIN, **options)
	require(len(entries) == 962 and not imports)
	for name, test in tests.items():
		print("PASS", build.OUT.name, name, test(sections, entries), flush=True)


if __name__ == "__main__":
	main()
