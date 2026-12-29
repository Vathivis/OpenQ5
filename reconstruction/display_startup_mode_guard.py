"""Exercise the guarded hardware-test setting before and after a corrected profile."""
from contextlib import ExitStack

import unicorn as uc
from unicorn import arm_const as arm

from board_link import CONFIG_FILE, CONSTRUCTOR
import display_hardware_mode as d
from display_hardware_mode import BASE, BED_ON, KEY, MODE, SENSOR, UI, Diagnostics, Service
from display_mode_sources import observe
from display_recovery_eof_choice import COLD, FATS, SAVED, prompt, quiet
from display_recovery_guard_checked import USABLE
from machine import REGS, require
from profile_provider_test import Independent, card, opened
from recovery_service_test import Recovery
from sd_blocks import LOCKS, VOLUME, VOLUMES
from sd_board_browser import SOURCE, call, scratch
from sd_board_mount import NAMES, PFT, Volume
from sd_board_resume import FAN, JOB
from sd_files import FILE
from sd_position import BED
from sd_profile import PATH
from settings import MIRROR
from thermal_board_test import ROOM, ThermalBoard, h, pwm


EARLY = b">cfg_multiple_language 0\n"
LANGUAGE = UI+0x1ed
CELL = 0x7a4


def make(sections, entries, profile, pending, clusters):
	fs, first = card(Independent(sections, entries), clusters, 2, profile)
	image = bytearray(2048)
	if pending:
		for name, payload in ((PFT, SAVED.ljust(100, b"\0")), (JOB, USABLE)):
			require(fs.call(opened, name, 7) == 0)
			fs.write(payload)
			fs.close()
		image[0x474:0x494] = JOB.ljust(32, b"\0")
	vol = Volume(clusters, 1, 0)
	vol.blocks = dict(fs.disks[0].blocks)
	return image, vol, fs.data+first-2


class Guarded(Service):
	def configuration(self):
		super().configuration()
		self.changes.clear()
		self.prior = self.m.read(MODE, 1), self.m.read(LANGUAGE, 1), self.eeprom[CELL]


def start(stack, sections, entries, panel, image, vol, mode, sensor, expected):
	b = Guarded(sections, entries, bytearray(image), False)
	b.mode, b.sensor, b.expect_fault = mode, sensor, bool(expected)
	b.connect(stack, panel, vol, dict(vol.blocks), False)
	b.changes = stack.enter_context(observe(b.m))
	try:
		b.start(0x55)
	except AssertionError as error:
		if not expected:
			raise
		require(isinstance(error.__cause__, uc.UcError) and error.__cause__.errno == uc.UC_ERR_INSN_INVALID)
		stop = d.fault_address()
		require(b.u.reg_read(arm.UC_ARM_REG_PC) == stop and b.u.reg_read(REGS[0]) == expected)
		require(b.m.read(stop, 2) >> 8 == 0xde)
	else:
		require(not expected)
	b.check()
	return b


def cold(b):
	m = b.m
	require(not b.visits["q5_relative_move"] and not b.answers and not b.seeks)
	require(not quiet(m) and not m.read(h.FIRST+12) and not m.read(BED+12) and not m.read(FAN, 1))
	require(not m.read(h.DUTY, 2) and not m.read(pwm.LATCH, 2) and not m.read(FILE))
	require(not m.read(LOCKS) and not m.read(LOCKS+12) and m.read(VOLUMES+4) == VOLUME)
	require(not b.visits["q5_print_time_start"] and not b.visits["q5_menu_30"])
	require(not b.visits["q5_set_hotend_target"] and not b.visits["q5_set_bed_target"])
	require(b.disk.blocks == b.volume.blocks and not any(op[0] for op in b.disk.transfers))
	require(b.u.mem_read(MIRROR, 2048) == b.eeprom)


def blocked(b, values):
	m = b.m
	require(b.prior == (0, 1, 1) and not m.read(LANGUAGE, 1))
	require(b.changes == [(0, 1, value) for value in values])
	require(m.read(MODE, 1) == 1 and not m.read(BED_ON, 1) and m.read(SENSOR, 1) == b.sensor)
	require(not b.startup and not b.interrupts and not m.read(d.PAGE, 1))
	require(b.stages == [CONSTRUCTOR, CONFIG_FILE] and b.opens == [(PATH, 1)])
	require(b.visits["q5_file_close"] == 1 and not b.visits["q5_spi_write"])
	require(not any(b.visits["q5_"+name] for name in ("init_heater_channels", "serial_start",
		"printer_setup", "init_timers", "load_resume_file", "menu_01", "dialog_screen", "main_loop")))
	# The earlier persistent option changed in RAM. Its scheduled write
	# must not run when either validation fails.
	require(b.eeprom == b.before_settings and b.chip.access == b.access_before)
	cold(b)


def report(b, pending, bed=False):
	for _ in range(3):
		ThermalBoard.elapsed(b, ROOM, ROOM)
		cold(b)
	b.send(b"M105\n")
	require(b.uart[-1] == (COLD if bed else b"M105\nok 0\r\nT:25.00 /0 @:0\r\n"), b.uart[-1])
	require(b.visits["q5_dispatch_command"] == 1)
	if pending:
		prompt(b)
	else:
		d.home(b)
	cold(b)
	b.check()


def accepted(b, pending, values):
	d.stage_check(b, pending)
	require(b.prior == (0, 1, 1) and b.changes == [(0, 1, value) for value in values])
	require(b.m.read(LANGUAGE, 1) == b.eeprom[CELL] == 0)
	require(b.chip.access["write", CELL] == b.access_before["write", CELL]+1)
	require(not b.m.read(BED_ON, 1))
	report(b, pending)


def edit(vol, sector, old, new):
	# A replacement sector is an external input between boots. Keep the
	# file size, all other sectors and the entire EEPROM from the stop.
	block = vol.blocks[sector]
	require(len(old) == len(new) and block.count(old) == 1)
	vol.blocks[sector] = block.replace(old, new)


def retry(sections, entries, panel, clusters):
	data = EARLY+BASE+b"5\n"+KEY+b" 1\n"
	image, vol, sector = make(sections, entries, data, True, clusters)
	for code, status in ((5, 7), (1, 8)):
		with ExitStack() as stack:
			b = start(stack, sections, entries, panel, image, vol, 1, code, status)
			blocked(b, [1])
			image = bytes(b.eeprom)
		if code == 5:
			edit(vol, sector, BASE+b"5", BASE+b"1")
	edit(vol, sector, KEY+b" 1", KEY+b" 0")
	with ExitStack() as stack:
		b = start(stack, sections, entries, panel, image, vol, 0, 1, 0)
		accepted(b, True, [0])
		# Remove only the generated configuration in the virtual drive.
		# No modification of a recovery file or a live job is requested.
		with scratch([b]):
			b.m.write(SOURCE, PATH+b"\0")
			call([b], 0, "fat_unlink", SOURCE)
		image = bytes(b.eeprom)
		vol.blocks = dict(b.disk.blocks)
	with ExitStack() as stack:
		b = NoProfile(sections, entries, bytearray(image), False)
		b.connect(stack, panel, vol, dict(vol.blocks), False)
		with observe(b.m) as b.changes:
			b.start(0x55)
			require(b.opens == [(name, 1) for name in (PATH, *NAMES)])
			require(not b.m.read(MODE, 1) and b.m.read(BED_ON, 1) == 1)
			require(not b.m.read(LANGUAGE, 1) and not b.eeprom[CELL])
			report(b, True, bed=True)
			require(not b.changes)


class NoProfile(Recovery):
	# No profile remains. Track stores after the defaults and EEPROM load.
	def configuration(self):
		super().configuration()
		require(not self.m.read(MODE, 1))
		self.changes.clear()


def controls(sections, entries, panel):
	# Comments leave the default unchanged. A real assignment, a wrapped
	# value or a later assignment can still enable mode 1.
	cases = (
		(True, 1, b"# "+KEY+b" 1\n", [], 0),
		(True, 1, KEY+b" 1\n", [1], 8),
		(False, 1, KEY+b" 257", [1], 8),
		(False, 1, KEY+b" 0\n"+KEY+b" 1\n", [0, 1], 8),
		(True, 5, KEY+b":1\n", [0], 0),
		(False, 5, KEY+b" 2\n", [2], 0),
		(True, 1, KEY+b" 1\n"+KEY+b" 0\n", [1, 0], 0),
		(False, 1, b">cfg_Standby_mode 0\n", [], 0),
	)
	for pending, code, tail, values, status in cases:
		data = EARLY+BASE+str(code).encode()+b"\n"+tail
		image, vol, _ = make(sections, entries, data, pending, 70000)
		with ExitStack() as stack:
			mode = values[-1] if values else 0
			b = start(stack, sections, entries, panel, image, vol, mode, code, status)
			if status:
				blocked(b, values)
			else:
				accepted(b, pending, values)


def verify(sections, entries):
	panel = Diagnostics(sections, entries)
	for clusters in FATS:
		retry(sections, entries, panel, clusters)
	controls(sections, entries, panel)
	return dict(sensor_stops=3, diagnostic_stops=6, corrected=3, after_profile_removal=3,
		other_inactive=5, prompt=9, home=2, sensor_passes=33)
