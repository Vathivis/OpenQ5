"""Exercise hardware test mode with the actual GUI and card in the emulator."""
from contextlib import ExitStack
from io import BytesIO
from random import Random
from struct import pack

from elftools.elf.elffile import ELFFile
import unicorn as uc
from unicorn import arm_const as arm

import build
from board_link import CONFIG_FILE, CONSTRUCTOR, RESET_COUNTS
from display_leveling import MENU, PAGE, UI
from display_network_linked import object_at
from display_panel_linked import HOME_KEYS, HOME_SMALL, test_flash
from display_print_test import PRINT
from display_prompts import DIALOG
from display_recovery_eof_choice import CLOCK, SAVED, prompt
from display_recovery_guard_checked import USABLE
from display_reset_board import POSITION as TOUCH
from machine import FLASH, REGS, SRAM, require
from platform_test import VTOR, inputs
from profile_provider_test import Independent, card, opened
from recovery_service_test import Recovery
from reports import output
from sd_blocks import LOCKS, VOLUME, VOLUMES
from sd_board_browser import ICONS, scratch
from sd_board_job import ControlPanel
from sd_board_mount import Volume, NAMES, PFT, compare, models
from sd_board_restore import SeekBoard
from sd_board_resume import FAN, JOB
from sd_board_select import CANCEL, OK, PRINT_KEYS
from sd_board_touch import PAUSED, RUNNING
from sd_card import TYPE, MODE as CARD_MODE
from sd_command_service import SELECTED
from sd_config_tail import CHANGED, VALUE, apply, fragments
from sd_files import FILE
from sd_init import command_list
from sd_position import BED, HEATERS, RECORD, floating
from sd_profile import PATH
from sd_reopen import STATUS
from settings import MIRROR
from thermal_board_test import ThermalBoard, link, h, pwm
from thermal_sensor_test import ABSENT
from thermal_startup_motion_test import Clock, IRQS, TIM2, TIM4, SYSTICK, ROOM


MODE, BED_ON, SENSOR = UI+0x1ec, UI+0x291, UI+0x223
BASE = b">NUM_EXTRUDER 1\n>HAVE_HEATED_BED 0\n>HEATED_BED_SENSOR_TYPE "
KEY = b">cfg_hardware_test_enable"
TEST_FILE = b"1:/mks_test.txt"
DIAG = 0x2000273c
MINIMUM = UI+0x27c
BACK = (270, 160)
HOT = b"M105\nok 0\r\nT:25.00 /50 B:25.00 /50 B@:255 @:255\r\n"
STEPS = (3148, 3148, 16000, 7200)


def verify_fragment(pair):
	# The stock entry and reader for these lines are absent. Compare only
	# the known fragment using the shared frame and branch-exit adapter.
	pair.reset()
	cases = (
		(b" 1\n", b"1", 1), (b":1\n", b":1", 0), (b": 1\r\n", b":1", 0),
		(b"\t1#on\n", b"1", 1), (b" 0\r\n", b"0", 0), (b" 257#hi", b"257", 1),
		(b" 2\n", b"2", 2), (b" 3\n", b"3", 3), (b" 1 #on", b"1", 1),
		(b" 01\n", b"01", 1), (b" 1:0\n", b"1:0", 1), (b" 1.0\n", b"1.0", 1),
		(b"\n", b"", 0))
	with fragments(pair) as view:
		for suffix, value, mode in cases:
			view.write(MODE, 0x55, 1)
			view.write(CHANGED, 0)
			require(not apply(view, KEY+suffix))
			m = view.original
			require(m.read(MODE, 1) == mode and m.string(VALUE) == value and not m.read(CHANGED))
		require(view.counts.total() == len(cases))
	return len(cases)


class Diagnostics(ControlPanel):
	def __init__(self, sections, entries):
		super().__init__(sections, entries)
		self.extra.update({FLASH+k: text+b"\0" for k, text in {
			0x42afc: b"Test", 0x42b20: b"SD ok", 0x42b28: b"SD err",
			0x42b30: b"A yes", 0x42b44: b"A no", 0x42b58: b"B yes", 0x42b68: b"B no",
			0x42b88: b"%d/%d/%d"}.items()})
		icons = [(name, 32, 35) for name in HOME_SMALL]
		icons.extend((name, 78, 104) for name in HOME_KEYS+ICONS+PRINT_KEYS+PAUSED+RUNNING+(0x42b78,))
		self.files = test_flash(self.extra, icons, 0)
		self.files.update({0: pack("<I", 0xaa558761), 0x600000: bytes(4)})


def medium(sections, entries, profile, pending):
	clusters = 70000
	fs, _ = card(Independent(sections, entries), clusters, 2, profile)
	image = bytearray(2048)
	if pending:
		for name, payload in ((PFT, SAVED.ljust(100, b"\0")), (JOB, USABLE)):
			require(fs.call(opened, name, 7) == 0)
			fs.write(payload)
			fs.close()
		image[0x474:0x494] = JOB.ljust(32, b"\0")
	vol = Volume(clusters, 1, 0)
	require(fs.data == vol.data)
	vol.blocks = dict(fs.disks[0].blocks)
	return image, vol


class Timing:
	"""Run timer handlers at receiver polls while page 30 waits for movement."""
	in_test = False
	expect_fault = False

	def connect(self, *args):
		super().connect(*args)
		self.startup = []
		self.text = []
		self.moves = []
		self.at(self.entries["q5_receive_commands"], self.receive)
		self.at(self.entries["q5_relative_move"], self.move)
		self.at(self.entries["q5_draw_text_at"], self.draw)
		for label in ("gui_init", "derive_config", "pulse_startup_pins", "menu_clear", "menu_30", "main_loop"):
			self.at(self.entries["q5_"+label], self.stage, label)

	def move(self, u, pc, width, arg):
		self.moves.append(tuple(u.reg_read(reg) for reg in REGS[:4]))

	def draw(self, u, pc, width, arg):
		if self.m.read(PAGE, 1) == 30:
			self.text.append((self.m.string(u.reg_read(REGS[0])), u.reg_read(REGS[1]), u.reg_read(REGS[2])))

	def stage(self, u, pc, width, key):
		m = self.m
		self.startup.append((key, m.read(PAGE, 1)))
		if key in ("gui_init", "derive_config"):
			override = self.mode == 1 and key == "derive_config"
			require(m.read(MODE, 1) == self.mode and m.read(SENSOR, 1) == self.sensor)
			require(m.read(BED_ON, 1) == override and m.read(MINIMUM) == floating(5 if override else 150))
		elif key == "pulse_startup_pins":
			# The first menu has been built. Its handle can later be
			# reused, so inspect the callback while the window exists.
			pending = m.read(PAGE, 1) == 21
			window = m.read(DIALOG+4 if pending else 0x2000c9c8, 2)
			require(window and m.read(object_at(m, window)+16) == FLASH+(0x25961 if pending else 0x24f79))
			if pending:
				require(m.read(DIALOG, 1) == 2 and m.read(DIALOG+12, 2) and m.read(DIALOG+14, 2))
		elif key == "menu_30":
			require(not self.in_test and self.interrupts == {"systick_irq": 500})
			self.in_test = True
			self.clock = Clock(m)
			m.write(pwm.SAMPLES, pack("<4H", ROOM, 13, ROOM, 27))

	def wait_clock(self, u, pc, width, arg):
		# The usual two 250 ms intervals end before the motion waits.
		if not self.in_test:
			super().wait_clock(u, pc, width, arg)

	def receive(self, u, pc, width, arg):
		if not self.in_test or not self.m.read(link.motor.COUNT):
			return
		if self.returning_rx:
			self.returning_rx = False
			return
		self.motion_poll = True
		u.emu_stop()

	def run_wait(self):
		# Advance for at most 20 ms per receiver poll. The firmware owns
		# movement, queue removal, temperature service and every ISR.
		require(not self.u.reg_read(arm.UC_ARM_REG_PRIMASK))
		self.motion_poll = False
		m = self.m
		end = self.clock.now+72000*20
		while m.read(link.motor.COUNT) and self.clock.now < end:
			base = self.clock.first()
			if base != SYSTICK:
				m.write(base+16, 1, 2)
			self.interrupt(IRQS[base])
			self.clock.advance(m, base)
			require(self.clock.count[SYSTICK] < 30000)
		self.returning_rx = bool(m.read(link.motor.COUNT))
		self.u.emu_start(self.entries["q5_receive_commands"] | 1, 0, **self.limits)

	def start(self, fill):
		if self.mode != 1 or self.expect_fault:
			return super().start(fill)
		# Board.start normally sees exactly 500 SysTicks. The diagnostic
		# waits require three more streams before the first normal poll.
		m, u = self.m, self.u
		self.in_test = self.returning_rx = self.motion_poll = False
		m.write(SRAM, bytes([fill])*65536)
		inputs(m, Random(0x72bbc), 0, 1, 1)
		u.reg_write(arm.UC_ARM_REG_SP, self.vectors[0])
		u.emu_start(self.vectors[1], 0, **self.limits)
		while self.timer_pending:
			require(self.clock_reads <= 2)
			self.timer_pending = False
			for _ in range(250):
				self.interrupt("systick_irq")
			self.clock_reads += 1
			self.restarting = True
			u.emu_start(self.entries["q5_tick_count"] | 1, 0, **self.limits)
		while self.motion_poll:
			self.run_wait()
		require(self.paused and not any(m.inputs.values()), hex(u.reg_read(arm.UC_ARM_REG_PC)))
		self.uart.append(output(m))
		require(m.read(VTOR) == FLASH and m.cpu.mem_read(MIRROR, 2048) == self.eeprom)
		require(command_list([e for e in m.events if e[0] == "write"]) == self.card.commands)
		require(b"start\r\n" in self.uart[0])
		require(self.registered == self.request and self.frame is None)
		require(m.read(TYPE, 1) == self.disk.kind and m.read(CARD_MODE, 1) == 1)
		require(not any(self.replies.values()) and not self.calls)
		require(m.read(0x2000a622, 1) == self.delta)
		require(self.in_test and not self.returning_rx and not m.read(link.motor.COUNT))
		require(m.read(h.TICK) == 500+self.clock.now//72000)
		if not self.original and (log := RESET_COUNTS.get()) is not None:
			log["runs"].append((self.visits, self.interrupts))


class Mapped(Timing, SeekBoard):
	def configuration(self):
		# Give both mapped callers the same three bytes at the absent
		# settings call. The card reader is tested on Service separately.
		self.m.write(MODE, self.mode, 1)
		self.m.write(BED_ON, 0, 1)
		self.m.write(SENSOR, self.sensor, 1)


class Service(Timing, Recovery):
	def configuration(self):
		super().configuration()
		self.before_settings = bytes(self.eeprom)
		self.access_before = self.chip.access.copy()


def stage_check(b, pending):
	m = b.m
	enabled = b.mode == 1
	first = 21 if pending else 1
	want = [("gui_init", 0), ("derive_config", 0)]
	if pending:
		want.append(("menu_clear", 21))
	want.append(("pulse_startup_pins", first))
	if enabled:
		want.extend((("menu_clear", first), ("menu_30", first)))
	want.append(("main_loop", 30 if enabled else first))
	require(b.startup == want, b.startup)
	require(m.read(MODE, 1) == b.mode and m.read(BED_ON, 1) == enabled)
	require(m.read(SENSOR, 1) == b.sensor and m.read(MINIMUM) == floating(5 if enabled else 150))
	require(not any(e[0] == "touch" and e[2] for e in m.events))
	paths = [*([PATH] if isinstance(b, Service) else []), *NAMES]
	opens = [(x, 1) for x in paths]+([(TEST_FILE, 18)] if enabled else [])
	require(b.opens == opens, b.opens)
	require(not b.calls and not b.answers and not b.seeks)
	require(not m.read(FILE) and not m.read(STATUS, 1) and not m.read(LOCKS) and not m.read(LOCKS+12))
	require(m.string(SELECTED) == (JOB if pending else b"notValid"))
	check_record(b, pending)
	if enabled:
		require(b.moves == [(1574, 1574, 8000, 0), (0xfffff9da, 0xfffff9da, 0xffffe0c0, 0)]+
			[(0, 0, 0, 1800), (0, 0, 0, 0xfffff8f8)]*2)
		require(link.pulses(m.events) == STEPS)
		require((b.clock.count[TIM2], b.clock.count[TIM4], b.clock.count[SYSTICK]) == (23210, 11723, 3436))
		require(b.text == [(b"Test", 20, 0)]+[(b"25/25/25", 0, 40)]*7+
			[(b"SD ok", 0, 100), (b"A no", 0, 130), (b"B yes", 0, 170)], b.text)
		require(m.read(HEATERS+4) == BED and m.read(DIAG+76) == 8)
		require(b"TargetExtr0:50\r\nTargetExtr1:50\r\nFanspeed:255\r\n" in b.uart[0])
		diagnostic(b, pending)
		targets(b, 0)
		media_check(b)
	else:
		require(not b.moves and not b.text and not any(link.pulses(m.events)))
		require(not m.read(FAN, 1) and not m.read(BED+12) and not m.read(m.read(HEATERS)+12))
		require(not m.read(h.DUTY, 2) and not m.read(pwm.LATCH, 2))
		require(b.disk.blocks == b.volume.blocks and not any(row[0] for row in b.disk.transfers))
		if pending:
			prompt(b)
		else:
			home(b)


def media_check(b):
	vol, disk = b.volume, b.disk.blocks
	writes = [n for write, n, _, _ in b.disk.transfers if write]
	# The test file is created, filled and removed. The payload remains
	# in the freed data sector. The other files must stay unchanged.
	require(len(writes) == 10 and writes.count(vol.root) == 3, writes)
	require(disk[vol.first] == vol.blocks[vol.first] and disk[vol.first+vol.width] == vol.blocks[vol.first+vol.width])
	changed = {n for n, data in disk.items() if data != vol.blocks.get(n)}
	require({vol.root, 1} <= changed and len(changed) == 3, changed)
	data, = changed-{vol.root, 1}
	require(data > vol.data and disk[data][:8] == b"SD TEST!")
	before, after = vol.blocks[vol.root], disk[vol.root]
	deleted = [i for i in range(0, 512, 32) if before[i:i+32] != after[i:i+32]]
	require(deleted and all(after[i] == 0xe5 for i in deleted))
	require(after[deleted[-1]+1:deleted[-1]+11] == b"KS_TESTTXT", after[deleted[-1]:deleted[-1]+11])


def check_record(b, pending):
	m = b.m
	require(m.read(RECORD, 1) == b.eeprom[0x44c] == (0xa8 if pending else 0))
	require(m.cpu.mem_read(PRINT, 6) == (CLOCK if pending else bytes(6)))
	require(not b.answers and not b.seeks and not m.read(FILE) and not m.read(STATUS, 1))


def diagnostic(b, pending):
	m = b.m
	stack = b"\x01\x15\x1e" if pending else b"\x01\x1e"
	require(m.read(PAGE, 1) == 30 and m.read(MENU+50, 1) == len(stack)-1)
	require(m.cpu.mem_read(MENU, len(stack)) == stack)
	window = m.read(DIAG+16, 2)
	with scratch([b]):
		require(window and b.call("window_valid", (window,)) == 1)
		require(m.read(object_at(m, window)+16) == FLASH+0x42411)
		require(b.call("window_at", OK) == b.call("window_at", CANCEL) == 1)
		require(b.call("window_at", BACK) == m.read(DIAG+20, 2) != 0)


def home(b):
	m = b.m
	require(m.read(PAGE, 1) == m.read(MENU, 1) == 1 and not m.read(MENU+50, 1))
	window = m.read(0x2000c9c8, 2)
	with scratch([b]):
		require(window and b.call("window_valid", (window,)) == 1)
		require(m.read(object_at(m, window)+16) == FLASH+0x24f79)


def targets(b, phase):
	m = b.m
	require(m.read(m.read(HEATERS)+12) == m.read(BED+12) == floating(50))
	require(m.read(FAN, 1) == 255 and not m.read(link.motor.COUNT))
	require(m.read(h.DUTY, 2) == (0xffff if phase else 0))
	require(m.read(pwm.LATCH, 2) == (0xffff if phase >= 2 else 0))


def touch_sample(b, index):
	m = b.m
	m.events.clear()
	if index < 3:
		b.bus.point(*BACK)
	else:
		b.bus.release()
	end = m.read(h.TICK)+23
	while m.read(h.TICK) < end:
		base = b.clock.first()
		if base != SYSTICK:
			m.write(base+16, 1, 2)
		b.interrupt(IRQS[base])
		b.clock.advance(m, base)
	b.respond()
	b.run_to_poll(b.resume)
	require(m.read(TOUCH+8, 1) == (index in (1, 2)))
	if index in (1, 2):
		require((m.read(TOUCH), m.read(TOUCH+4)) == BACK)


def follow(boards, pending):
	count = 0

	def check(label, phase, after=False):
		nonlocal count
		for b in boards:
			b.check()
			check_record(b, pending)
			targets(b, phase)
			require(not any(link.pulses(b.m.events)))
			if after:
				home(b)
			else:
				diagnostic(b, pending)
		compare(boards, label)
		count += 1

	for phase in range(1, 4):
		for b in boards:
			ThermalBoard.elapsed(b, ROOM, ROOM)
		check(("ADC", phase), phase)
	for b in boards:
		b.send(b"M105\n")
		require(b.uart[-1] == HOT)
	check("before Back", 3)
	for index in range(4):
		for b in boards:
			touch_sample(b, index)
		check(("touch", index), 3, index == 3)
	for phase in range(2):
		for b in boards:
			ThermalBoard.elapsed(b, ROOM, ROOM)
		check(("home ADC", phase), 3, True)
	for b in boards:
		b.send(b"M105\n")
		require(b.uart[-1] == HOT)
	check("after Back", 3, True)
	return count


def exercise(systems, panel, image, vol, pending, mode, sensor, service):
	with ExitStack() as stack:
		boards = []
		for code, addresses, blob in systems:
			cls = Service if service else Mapped
			b = cls(code, addresses, bytearray(image), False, blob)
			b.mode, b.sensor = mode, sensor
			b.connect(stack, panel, vol, dict(vol.blocks), False)
			b.start(0x55)
			b.check()
			stage_check(b, pending)
			boards.append(b)
		compare(boards, ("first poll", pending, mode, sensor))
		return 1+(follow(boards, pending) if mode == 1 else 0)


def verify_board(sections, entries, raw, offsets):
	"""Mapped continuation only. No SD configuration reader is supplied."""
	panel = Diagnostics(sections, entries)
	systems = list(models(sections, entries, raw, offsets))
	checks = 0
	for pending in (False, True):
		image, vol = medium(sections, entries, None, pending)
		for mode in (0, 1):
			checks += exercise(systems, panel, image, vol, pending, mode, 1, False)
	return checks


def fault(sections, entries, panel, stop, data, pending, code, status=7):
	image, vol = medium(sections, entries, data, pending)
	with ExitStack() as stack:
		b = Service(sections, entries, bytearray(image), False)
		b.mode, b.sensor, b.expect_fault = 1, code, True
		b.connect(stack, panel, vol, dict(vol.blocks), False)
		try:
			b.start(0x55)
		except AssertionError as error:
			require(isinstance(error.__cause__, uc.UcError) and error.__cause__.errno == uc.UC_ERR_INSN_INVALID)
			require(b.u.reg_read(arm.UC_ARM_REG_PC) == stop and b.u.reg_read(REGS[0]) == status)
			require(b.m.read(stop, 2) >> 8 == 0xde)
		else:
			raise AssertionError("Expected settings rejection", code, status)
		m = b.m
		require(b.stages == [CONSTRUCTOR, CONFIG_FILE] and b.opens == [(PATH, 1)])
		require(m.read(MODE, 1) == 1 and not m.read(BED_ON, 1) and m.read(SENSOR, 1) == code)
		require(m.read(VOLUMES+4) == VOLUME and not m.read(LOCKS) and not m.read(LOCKS+12))
		require(b.eeprom == b.before_settings and b.chip.access == b.access_before)
		require(b.disk.blocks == vol.blocks and not any(op[0] for op in b.disk.transfers))
		require(b.visits["q5_file_close"] == 1 and not b.startup and not b.interrupts and not b.moves)
		require(not any(b.visits["q5_"+name] for name in ("init_heater_channels", "serial_start",
			"printer_setup", "init_timers", "load_resume_file", "dialog_screen", "menu_01", "menu_30")))
		b.check()


def fault_address():
	elf = ELFFile(BytesIO((build.OUT/Service.executable).read_bytes()))
	return build.symbols(elf)["openq5_settings_fault"] & ~1


def verify(sections, entries):
	"""Use the real service reader, sensor guard, GUI, EEPROM and SD code."""
	panel = Diagnostics(sections, entries)
	stop = fault_address()
	for code in ABSENT:
		data = BASE+str(code).encode()+b"\n"+KEY+b" 1\n"
		fault(sections, entries, panel, stop, data, True, code)
	checks = 0
	for pending in (False, True):
		for mode, sensor, data in (
			(0, 5, BASE+b"5\n"+KEY+b":1\n"),
			(1, 1, BASE+b"1\n"+KEY+b" 1\n"),
			(1, 1, BASE+b"5\n"+KEY+b" 1\n>HEATED_BED_SENSOR_TYPE 1\n"),
		):
			image, vol = medium(sections, entries, data, pending)
			checks += exercise([(sections, entries, None)], panel, image, vol, pending, mode, sensor, True)
	return dict(sensor_stops=len(ABSENT), colon=2, space=2, corrected=2, checks=checks)
