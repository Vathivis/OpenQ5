"""Two config_init paths with the compiled reader, including a failed second data sector."""
import unicorn as uc
from unicorn import arm_const as arm

from board_link import CONFIG_FILE, CONSTRUCTOR, GLOBALS_SIZE
from grid_service_test import Independent, Profile, UI, Volume, bits, card
from machine import FLASH, REGS, SRAM, require
from mapped_jobs import MappedJobs
from sd_blocks import LOCKS
from sd_board_irq import InterruptBoard
from sd_board_mount import compare
from sd_card import ARG
from sd_files import FILE
from sd_reads import DMA, dma_value
from settings_fault_test import PART, READ, VALID
from thermal_provider_fields import entry


class Reader(Profile, InterruptBoard):
	def capture(self, u, pc, width, user):
		if u.reg_read(REGS[0]) == CONFIG_FILE:
			require(self.sp_in is None and u.reg_read(REGS[1]) == FILE)
			self.sp_in = u.reg_read(arm.UC_ARM_REG_SP)
			self.prior = bytes(self.eeprom)

	def resume_config(self, u, pc, width, user):
		require(u.reg_read(REGS[0]) == 1 and u.reg_read(arm.UC_ARM_REG_SP) == self.sp_in)
		self.returned = True

	def schedule(self, u, pc, width, user):
		if not self.pending or self.suspended:
			return super().schedule(u, pc, width, user)
		sector = self.disk.reg(ARG)
		if self.fail and sector == self.first+1:
			self.failure, self.fault = len(self.served), 2
		super().schedule(u, pc, width, user)
		dest = dma_value(self.m, 0x50)
		if dest >= SRAM+GLOBALS_SIZE:
			require(self.sp_in and u.reg_read(arm.UC_ARM_REG_SP) < dest <= self.sp_in-512)
			if not self.disk.transfers[-1][-1]:
				require(u.mem_read(dest, 512) == self.disk.blocks[sector])
			self.buffers.append(dest)


def verify(sections, entries, raw, offsets):
	routes = MappedJobs(raw, offsets)
	v = Volume(7000, 1, 0)
	# Include a RAM-only setting and staged EEPROM and SPI records before the fault.
	data = (PART+b">cfg_G33_delta_radius 88\n>message_version:test\n").ljust(512)+b"\n"+VALID
	fs, cluster = card(Independent(sections, entries), 7000, 2, data)
	blocks = dict(fs.disks[0].blocks)
	for fail in (True, False):
		boards = []
		for original in (True, False):
			b = Reader(sections, dict(entries), bytes(2048), True)
			b.attach_irq(v, 2, blocks)
			b.request, b.returned, b.fail = False, False, fail
			b.sp_in, b.buffers, b.first = None, [], fs.data+cluster-2
			b.at(routes.resume, b.capture)
			if original:
				routes.attach(b.m, b.entries, (CONFIG_FILE,), callers=("q5_config_init",),
					linked=tuple("q5_"+n for n in b.devices))
				b.at(FLASH+0x3f6fc, b.resume_config)
			try:
				b.start(0x5a)
			except AssertionError as error:
				require(fail and isinstance(error.__cause__, uc.UcError)
					and error.__cause__.errno == uc.UC_ERR_INSN_INVALID, error)
				require(b.u.reg_read(arm.UC_ARM_REG_PC) == entry("openq5_settings_fault"))
				require(b.u.reg_read(REGS[0]) == READ and b.stages == [CONSTRUCTOR, CONFIG_FILE])
				require(b.disk.transfers[-1] == (False, b.first+1, 1, True) and b.served[-1] == 2)
				require(b.m.read(UI+0x234) == bits(123) and not b.visits["q5_printer_setup"])
				require(not b.calls["spi_write"] and b.eeprom == b.prior and not b.returned)
			else:
				require(not fail and b.returned == original and b.calls["spi_write"] == 1)
				require(b.eeprom[0x7e1:0x7e5] == (88).to_bytes(4, "little"))
			require(not b.registered and not b.m.read(FILE) and not b.m.read(LOCKS) and b.disk.blocks == blocks)
			b.check()
			boards.append(b)
		a, b = boards
		require(a.sp_in+40 == b.sp_in and len(a.buffers) == len(b.buffers) == 2)
		require(a.disk.transfers == b.disk.transfers and a.served == b.served and a.opens == b.opens)
		require(a.stages == b.stages and a.calls == b.calls and a.interrupts == b.interrupts)
		require(a.eeprom == b.eeprom and a.u.mem_read(SRAM, GLOBALS_SIZE) == b.u.mem_read(SRAM, GLOBALS_SIZE))
		differences = []
		for x, y in zip(a.m.events, b.m.events, strict=True):
			if x != y:
				require(x[:3] == y[:3] == ("write", DMA+0x50, 4) and x[3]+40 == y[3])
				differences.append((x[3], y[3]))
		require(differences == list(zip(a.buffers, b.buffers, strict=True)))
		if not fail:
			for board in boards:
				board.send(b"M114\n")
				require(board.uart[-1] == b"M114\nok 0\r\nX:0.00 Y:0.00 Z:0.000 E:0.0000\r\n")
			compare(boards, "clean restart")
	require(routes.calls == {CONFIG_FILE: 2})
	return dict(pairs=2, failed=1, continued=1, calls=routes.calls[CONFIG_FILE])
