# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Cold emulator exercise with no vendor input, supplied firmware returns or resource pages."""
import argparse
from collections import Counter
from contextlib import contextmanager, ExitStack
from io import BytesIO
from pathlib import Path
from struct import pack, unpack_from
import sys
from types import SimpleNamespace
from unittest.mock import patch

from elftools.elf.elffile import ELFFile
import unicorn as uc
from unicorn import arm_const as arm

sys.path.insert(1, str(Path(__file__).resolve().parents[1]))

import build
from boot_check import HANDLERS
from card_job_test import Services
from display_bus import lcd, DATA, PANEL
from display_leveling import PAGE
from display_reset_board import TouchFlash
from lcd_setup_test import fsmc
from machine import FLASH, REGS, SRAM, require
from platform_test import VTOR
from profile_provider_test import card, PATH
from sd_board_mount import Volume, NAMES
from sd_independent import Independent, opened
from startup_service_test import StartupTrace
from thermal_board_test import ThermalBoard, ROOM, bits, pwm, h, link
from thermal_tune_boundary import sets

GUARDS = dict(confirm_recovery=True,
	check_recovery=True, check_sensors=True, panel_identifier=True, hold_recovery=True,
	protect_recovery_media=True, reject_diagnostics=True)
SLOT = {name: index for index, name in HANDLERS.items()}
PROFILE = (b">DRIVE_SYSTEM 3\r\n>NUM_EXTRUDER 1\r\n>HAVE_HEATED_BED 1\r\n>MIN_EXTRUDER_TEMP 175\r\n"
	b">EXT0_TEMPSENSOR_TYPE 1\r\n>HEATED_BED_SENSOR_TYPE 1\r\n>cfg_G33_delta_radius 88\r\n")


class Panel:
	"""The SPI chip contains generated pixel data and an ordinary name directory."""
	def __init__(self, extra=()):
		names = (b"tool", b"bed", b"fan", b"heat", b"tools", b"settings", b"files", b"turn")+extra
		files = {0: pack("<I", 0xaa558761), 0x600000: bytes(4), 0x104e: bytes(1), 0x8000: bytes([len(names)])}
		for row in range(10):
			files[0x9000+row*15360] = pack("<H", 0x5400+row)*(320*24)
		cursor = 0x3000
		for i, name in enumerate(names):
			for value in name+b"\0":
				files[cursor] = bytes([value])
				cursor += 1
			pixels = 32*35 if i < 3 or name == b"turn" else 78*104
			files[0x7000+4*i] = pack("<I", pixels*2)
			files[0x2f000+(i << 14)] = pack("<H", 0x4600+i)*pixels
		self.files = files

	@contextmanager
	def attach(self, machine, *, original):
		require(not original)
		pair = SimpleNamespace(machines=(machine,))
		device = TouchFlash(machine, self.files)
		with fsmc(pair), lcd(pair), device.attach():
			yield device
			require(device.touch is None and not device.axis)


class ColdBoard(Services):
	def __init__(self, sections, entries, image):
		super().__init__(sections, entries, image, True)
		self.names = build.symbols(ELFFile(BytesIO((build.OUT/self.executable).read_bytes())))
		self.vector_base = self.names["openq5_vectors"]
		self.routed = Counter()
		self.host_writes = Counter()

	def configuration(self):
		super().configuration()
		# Default initialization of a fresh EEPROM precedes profile input.
		self.before_profile = bytes(self.eeprom)

	def check_mappings(self):
		for start, last, _ in self.u.mem_regions():
			require(last < FLASH or start >= build.CODE, "Original flash mapped", hex(start))
			require(last < 0x08200000 or start >= 0x08201000, "Test resource page mapped")
		require(not self.devices and not self.m.handlers and not self.request and not self.registered)

	@contextmanager
	def watch_memory(self, fill):
		# The emulator writes SRAM once for the power-on pattern. All
		# subsequent host writes must match an active DMA transfer.
		write = self.u.mem_write
		def checked(address, payload):
			require(address >= SRAM, "Host wrote to program memory", hex(address))
			if SRAM <= address < SRAM+65536:
				if not self.host_writes:
					require(address == SRAM and payload == bytes([fill])*65536)
					self.host_writes["initial"] += 1
				else:
					self.dma_write(address, len(payload))
			return write(address, payload)

		reg_write = self.u.reg_write
		def register(reg, value):
			# The board model sets the initial stack and stacks interrupts.
			# Only the nested SDIO interrupt enters by setting PC directly.
			if reg == arm.UC_ARM_REG_PC:
				require(value == self.entries["q5_sdio_irq"] | 1 and self.suspended)
			else:
				require(reg in (arm.UC_ARM_REG_SP, arm.UC_ARM_REG_LR), "Host supplied register", reg)
			return reg_write(reg, value)

		self.check_mappings()
		with patch.object(self.u, "mem_write", checked), patch.object(self.u, "reg_write", register):
			yield
		self.check_mappings()
		require(self.host_writes["initial"] == 1 and not self.calls)

	def dma_write(self, address, length):
		# DMA1 ADC and SPI receive, DMA2 SDIO. A matching destination
		# alone is insufficient if the channel is off or sending data.
		for name, offset, source, width in (
			("adc", 0x20008, 0x4001244c, 2),
			("spi", 0x20044, 0x4000380c, 1),
			("sdio", 0x20444, 0x40018080, 4),
		):
			control, count, peripheral, dest = unpack_from("<4I", self.m.banks[0x40000000], offset)
			if control & 17 == 1 and dest == address and peripheral == source and length == width*count:
				self.host_writes[name] += 1
				return
		raise AssertionError("Unexpected host write to SRAM", hex(address), length)

	def interrupt_address(self, name):
		table = self.m.read(VTOR)
		require(table == self.vector_base, "Incorrect vector base", name, hex(table))
		target = self.m.read(table+4*SLOT[name])
		require(target == self.entries["q5_"+name] | 1, "Incorrect vector", name, hex(target))
		self.routed[name] += 1
		return target

	def adc_samples(self):
		# The ADC can supply four halfwords only after the C driver has
		# configured DMA1 channel 1 to write exactly that buffer.
		m = self.m
		require(m.read(0x40020008) == 0x5a1 and m.read(0x4002000c) == 4)
		require(m.read(0x40020010) == 0x4001244c and m.read(0x40020014) == pwm.SAMPLES)
		super().adc_samples()

	def call(self, *args):
		raise AssertionError("Unexpected injected function call")

	def supply(self, *args):
		raise AssertionError("Unexpected firmware response")

	def device(self, *args):
		raise AssertionError("Unexpected substituted driver")


def profile_volume(sections, entries, clusters, data, *, job=None):
	# A different CPU makes the card before reset. Only disk sectors cross
	# to the new CPU. The firmware registers and mounts the drive itself.
	fs, cluster = card(Independent(sections, entries), clusters, 2, data)
	if job is not None:
		name, contents = job
		require(not fs.call(opened, name, 7))
		for start in range(0, len(contents), 1024):
			fs.write(contents[start:start+1024])
		fs.close()
	volume = Volume(clusters, 1, 0)
	volume.blocks = dict(fs.disks[0].blocks)
	return volume, cluster


def outputs_off(b):
	m = b.m
	require(not sets(m) and not any(link.pulses(m.events)), "Heater or motor output")
	require(not m.read(pwm.DUTY, 2) and not m.read(pwm.LATCH, 2), "Heater duty")
	require(not m.read(h.FIRST+12) and not m.read(h.BED+12), "Heater target")
	require(not m.read(link.motor.COUNT), "Motion queued")


def report(b, line, text):
	b.send(line)
	require(b.uart[-1] == line+b"ok 0\r\n"+text, line, b.uart[-1])
	outputs_off(b)


class StartupBoard(StartupTrace, ColdBoard):
	pass


def power_on(sections, entries, clusters, fill, *, redraw=False):
	volume, cluster = profile_volume(sections, entries, clusters, PROFILE)
	b = StartupBoard(sections, entries, bytes(2048))
	m = b.m
	with ExitStack() as stack:
		b.connect(stack, Panel(), volume, volume.blocks, False)
		stack.enter_context(b.watch_memory(fill))
		b.start(fill)
		require(b.checked)
		outputs_off(b)
		require(b.stages == [1, 2, 3, 4] and b.opens == [(p, 1) for p in (PATH, *NAMES)])
		require((False, volume.data+cluster-2, 1, False) in b.disk.transfers)
		require(b.eeprom[0x7e1:0x7e5] == pack("<I", 88) and m.read(h.CONFIG+0x60) == bits(175))
		require(m.read(PANEL, 2) == 0x9341 and m.read(PAGE, 1) == 1)
		captions = [m.string(m.read(0x2000ab24+offset)) for offset in (4, 36, 32, 16)]
		require(captions == [b"HEAT", b"TOOLS", b"SETTINGS", b"FILES"])
		require(b.visits["q5_menu_01"] == 1 and b.visits["q5_fixed_glyph"])
		require(sum(event[:2] == ("write", DATA) for event in m.events) >= 320*240)
		require(b.host_writes["spi"] == 13)
		for line in (b"M104 S200\n", b"M140 S60\n", b"G1 E0.1 F600\n", b"M32 PRINT.GCO\n"):
			report(b, line, b"Error:Cold test only\r\n")
		report(b, b"M114\n", b"X:0.00 Y:0.00 Z:0.000 E:0.0000\r\n")
		report(b, b"M115\n", b"FIRMWARE_NAME:Robin\r\nPrinted filament:0.00m Printing time:0 days 0 hours 0 min\r\nPrinterMode:FFF\r\n")
		# Two redraws of the same fractional measurement used to add one
		# or two degrees to the reading shared with the heater controller.
		periods = 16 if redraw else 1
		measured = None
		for period in range(1, periods+1):
			ThermalBoard.elapsed(b, 684 if redraw else ROOM, ROOM)
			outputs_off(b)
			if measured is None:
				measured = m.read(h.FIRST+8)
			require(m.read(h.FIRST+8) == measured and m.read(h.BED+8) == bits(25))
			if period in (1, 4, 5, 6, 10, 15, 16):
				value = b"174.88" if redraw else b"25.00"
				report(b, b"M105\n", b"T:"+value+b" /0 B:25.00 /0 B@:0 @:0\r\n")
		if redraw:
			require(b.visits["q5_refresh_screen"] == 3 and b.visits["q5_home_tool_labels"] == 3)
		require(b.routed == b.interrupts+Counter(sdio_irq=len(b.served)))
		require(b.host_writes == Counter(initial=1, adc=periods+1, spi=17, sdio=len(b.served)))
		require(not b.commands and b.disk.blocks == volume.blocks and all(not row[0] for row in b.disk.transfers))
		b.check()
	print("PASS cold", clusters, "clusters, RAM", hex(fill), len(b.visits), "entries,", b.routed.total(), "interrupts")
	return set(b.visits)


def rejected(sections, entries, data, mark, code):
	volume, _ = profile_volume(sections, entries, 1024, data)
	image = bytearray(2048)
	image[0x44c] = mark
	b = ColdBoard(sections, entries, image)
	with ExitStack() as stack:
		b.connect(stack, Panel(), volume, volume.blocks, False)
		stack.enter_context(b.watch_memory(0x5c))
		try:
			b.start(0x5c)
		except AssertionError as error:
			# Only the deliberate trap in the compiled settings reader is
			# a valid failure. A bad memory access must fail the test.
			if not isinstance(error.__cause__, uc.UcError) or error.__cause__.errno != uc.UC_ERR_INSN_INVALID:
				raise
			require(b.u.reg_read(arm.UC_ARM_REG_PC) == b.names["openq5_settings_fault"] & ~1)
			require(b.u.reg_read(REGS[0]) == code, code, b.u.reg_read(REGS[0]))
		else:
			raise AssertionError("Cold test accepted an unsupported startup", mark, code)
		require(b.stages == [1, 2] and not b.visits["q5_printer_setup"] and b.opens == [(PATH, 1)])
		require(b.eeprom == b.before_profile and b.eeprom[0x44c] == mark)
		require(b.disk.blocks == volume.blocks and all(not row[0] for row in b.disk.transfers))
		require(not sets(b.m) and not any(link.pulses(b.m.events)))


def verify(sections, entries):
	reached = set()
	for clusters, fill in ((1024, 0), (7000, 0x5c), (70000, 0xff)):
		reached.update(power_on(sections, entries, clusters, fill, redraw=clusters == 7000))
	invalid = (
		(None, 0, 9), (b"", 0, 9), (PROFILE+b">DRIVE_SYSTEM 1\n", 0, 9),
		(PROFILE+b">NUM_EXTRUDER 2\n", 0, 9), (PROFILE+b">HAVE_HEATED_BED 0\n", 0, 9),
		(PROFILE+b">EXT0_TEMPSENSOR_TYPE 50\n", 0, 7), (PROFILE+b">HEATED_BED_SENSOR_TYPE 0\n", 0, 7),
		(PROFILE+b">cfg_hardware_test_enable 1\n", 0, 8),
		(PROFILE, 0xa7, 10), (PROFILE, 0xa8, 10),
	)
	for case in invalid:
		rejected(sections, entries, *case)
	print("PASS", len(invalid), "startup refusals and", len(reached), "distinct entries on the accepted paths")
	return dict(accepted=3, rejected=len(invalid), reached=len(reached))


def main():
	parser = argparse.ArgumentParser(description=__doc__)
	mode = parser.add_mutually_exclusive_group()
	mode.add_argument("--inspect-job", action="store_true", help="Exercise serial file inspection")
	mode.add_argument("--panel", action="store_true", help="Exercise touch and serial file inspection")
	args = parser.parse_args()
	name = "panel" if args.panel else "inspection" if args.inspect_job else "cold"
	build.OUT = Path("build/reconstruction")/name
	archive, owners = build.compile_sources()
	sections, entries, imports = build.link_test(archive, owners, application=True,
		provider=build.SERVICE_MAIN, **GUARDS, cold_start=True, inspect_job=args.inspect_job or args.panel,
		guard_selection=args.panel, inspection_panel=args.panel)
	require(len(entries) == 962 and not imports)
	if args.panel:
		import inspection_panel_test
		print("PASS panel", inspection_panel_test.verify(sections, entries))
	elif args.inspect_job:
		import cold_job_test
		print("PASS inspection", cold_job_test.verify(sections, entries))
	else:
		verify(sections, entries)


if __name__ == "__main__":
	main()
