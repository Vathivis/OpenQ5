"""Check both simulated temperature limits across a real settings reload and reset."""
from contextlib import ExitStack, contextmanager
from io import BytesIO

import unicorn as uc
from elftools.elf.elffile import ELFFile
from unicorn import arm_const as arm

import build
from board_link import CONFIG_FILE, CONSTRUCTOR
from card_job_test import ControlPanel, Services
from cold_start import PROFILE, outputs_off, profile_volume
from heater_window_test import GOOD, START, feed, tripped
from machine import REGS, require
from simulated_stop_test import STOP, off
from thermal_board_display_interrupt import run_timers
from thermal_board_test import TIM4, ThermalBoard, bits, h, pwm
from thermal_tune_boundary import sets

DRIVE, BED_MAX = 0x66c, 0x694
TOOL = b">MAX_EXTRUDER_TEMP 275\r\n"
BED = b">MAX_HEATED_BED_TEMP:110"
LIMITS = PROFILE+TOOL+BED


class Restart(Services):
	def configuration(self):
		# The original drive can already be 3 on a restart. Read it before
		# the provider opens the file. Do not supply a configuration reply.
		self.before = bytes(self.eeprom)
		require(self.m.read(h.CONFIG+4, 1) == self.before[DRIVE])
		require(self.u.mem_read(h.CONFIG+0x68, 4) == self.before[BED_MAX:BED_MAX+4])


@contextmanager
def boot(sections, entries, saved, data, reject=False):
	volume, _ = profile_volume(sections, entries, 1024, data)
	b = Restart(sections, entries, saved, True)
	with ExitStack() as stack:
		b.connect(stack, ControlPanel(sections, entries), volume, dict(volume.blocks), False)
		try:
			b.start(0x5c)
		except AssertionError as error:
			if not reject or not isinstance(error.__cause__, uc.UcError) or error.__cause__.errno != uc.UC_ERR_INSN_INVALID:
				raise
			names = build.symbols(ELFFile(BytesIO((build.OUT/b.executable).read_bytes())))
			require(b.u.reg_read(arm.UC_ARM_REG_PC) == names["openq5_settings_fault"] & ~1)
			require(b.u.reg_read(REGS[0]) == 9 and b.stages == [CONSTRUCTOR, CONFIG_FILE])
			require(not b.visits["q5_derive_config"] and not b.visits["q5_init_heater_channels"])
			require(not b.visits["q5_printer_setup"] and not b.interrupts["tim4_irq"])
			require(b.before == b.eeprom == saved)
		else:
			require(not reject, "Accepted incomplete heater settings", data)
			require(b.clock.count[TIM4] == 0 and not b.m.read(STOP, 3))
		outputs_off(b)
		yield b
		require(b.disk.blocks == volume.blocks and all(not row[0] for row in b.disk.transfers))
		if not reject:
			b.check()


def retained_drive(sections, entries):
	with boot(sections, entries, bytes(2048), LIMITS) as b:
		require(b.m.read(h.CONFIG+0x68) == bits(110))
		require(b.m.read(STOP+106, 2) == 2064)
		require(int.from_bytes(b.eeprom[BED_MAX:BED_MAX+4], "little") == bits(150))
		prior = bytearray(b.eeprom)
		require(prior[DRIVE] == 0)
		b.send(b"M206 T0 P1644 S3\n")
		prior[DRIVE] = 3
		require(b.eeprom == prior)
		outputs_off(b)
		return bytes(b.eeprom)


def restart(sections, entries):
	saved = retained_drive(sections, entries)
	# Exercise file absence, each missing key, a bad final assignment,
	# nonpositive limits and the zero-count end of the type 1 curve.
	rejected = (None, b"", PROFILE+TOOL, PROFILE+BED,
		PROFILE+TOOL+b">cfg_G33_delta_radius 91\n>MAX_HEATED_BED_TEMP 11O\n",
		LIMITS+b"\n>MAX_EXTRUDER_TEMP NaN\n",
		LIMITS+b"\n>MAX_HEATED_BED_TEMP 11O\n",
		LIMITS+b"\n>MAX_EXTRUDER_TEMP -1\n",
		LIMITS+b"\n>MAX_HEATED_BED_TEMP 0\n",
		LIMITS+b"\n>MAX_EXTRUDER_TEMP 500\n",
		LIMITS+b"\n>MAX_HEATED_BED_TEMP 501\n")
	for data in rejected:
		with boot(sections, entries, saved, data, reject=True):
			pass
	# A complete last line needs no newline. An explicit correction
	# replaces the earlier value before the first timer interrupt.
	for count, data in ((2063, LIMITS), (2064, PROFILE+TOOL+b">MAX_HEATED_BED_TEMP 150\n"+BED)):
		with boot(sections, entries, saved, data) as b:
			m = b.m
			require(m.read(h.CONFIG+0x68) == bits(110) and b.eeprom == saved)
			require([m.read(STOP+i, 2) for i in (104, 106, 108)] == [131, 2064, 4044])
			b.send(START[1])
			ThermalBoard.elapsed(b, *GOOD)
			run_timers(b, 58, GOOD)
			require(m.read(h.DUTY, 2) == 0xff00 and not sets(m))
			m.events.clear()
			feed(b, 1, count)
			require(b.clock.count[TIM4] == 512 and not sets(m))
			if count == 2063:
				tripped(b)
			else:
				run_timers(b, 1, GOOD)
				port, mask = pwm.PORTS[1]
				require(sets(m) == [("write", port, 4, mask)] and m.read(pwm.LATCH, 2) == 0xff00)
				b.send(b"M112\n")
				off(m)
			require(b.eeprom == saved)
	return dict(boots=3+len(rejected), refusals=len(rejected), valid=3, pulses=1, range_stops=1)
