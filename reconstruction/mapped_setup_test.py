"""Exercise the visible printer setup call with the real OpenQ5 mount implementation."""
from collections import Counter
from contextlib import ExitStack, contextmanager
from unittest.mock import patch

from unicorn import arm_const as arm

from board_link import PRINT_SETUP
from cold_start import PROFILE, Panel, outputs_off, profile_volume, report
from grid_service_test import Independent, Profile, Volume, card
import inspection_panel_test as panel
from inspection_mount_test import ChangeCard, FRESH
from machine import FLASH, REGS, SRAM, require
from sd_blocks import LOCKS, VOLUME, VOLUMES
from sd_board_mount import compare
from sd_board_multi import MultiBoard
from sd_browser_page import STATE
from sd_command_service import SELECTED
from sd_files import FILE
from sd_position import MOUNTED
from settings_fault_test import VALID


def saved(u):
	return tuple(u.reg_read(r) for r in (*REGS[4:12], arm.UC_ARM_REG_SP))


class Observation:
	def observe(self, routes, original):
		self.before = self.after = None
		self.timer_mount = None
		self.taken = 0
		self.redirects = Counter()
		entries = routes.stock if original else self.entries
		self.at(entries["q5_printer_setup"], self.entered)
		self.at(entries["q5_home_delta"], self.unexpected)
		self.at(entries["q5_init_timers"], self.timers)
		self.at(routes.resume, self.capture)
		if original:
			linked = tuple("q5_"+n for n in (*self.devices, "tick_count"))
			for name in linked:
				self.at(routes.stock[name], self.count_redirect, name)
			routes.attach(self.m, self.entries, (PRINT_SETUP,), callers=("q5_printer_setup",), linked=linked)
			self.at(FLASH+0x16ad8, self.returned)

	def count_redirect(self, u, pc, width, name):
		self.redirects[name] += 1

	def entered(self, u, pc, width, unused):
		self.taken += 1
		self.entry_sp = u.reg_read(arm.UC_ARM_REG_SP)

	def unexpected(self, u, pc, width, unused):
		raise AssertionError("Unexpected homing request")

	def capture(self, u, pc, width, unused):
		if u.reg_read(REGS[0]) != PRINT_SETUP:
			return
		require(self.before is None and self.taken == 1 and u.reg_read(REGS[1]) == FILE)
		require(not self.m.read(FILE) and not self.m.read(LOCKS) and not self.m.read(LOCKS+12))
		require(self.m.read(VOLUMES+4) == VOLUME and not self.m.read(FILE+MOUNTED, 1))
		self.before = saved(u)
		self.transfers = len(self.disk.transfers)

	def returned(self, u, pc, width, unused):
		require(self.before == saved(u) and u.reg_read(REGS[0]) == 1 and self.after is None)
		self.after = self.m.read(FILE+MOUNTED, 1)

	def timers(self, u, pc, width, unused):
		require(self.before is not None and self.timer_mount is None)
		self.timer_mount = self.m.read(FILE+MOUNTED, 1)


def match(boards, expected):
	a, b = boards
	compare(boards, "setup")
	require(a.taken == b.taken == 1 and a.after == a.timer_mount == b.timer_mount == expected)
	require(a.transfers == b.transfers and a.served == b.served and a.card.commands == b.card.commands)
	# The Q5 frame saves nine registers and reserves another 36 bytes.
	# Omitting startup homing changes the compiled cold prologue.
	require(a.before[-1]+72 == a.entry_sp == b.entry_sp == b.before[-1]+b.frame_size)
	for board in boards:
		require(not board.request and not board.registered)
		board.check()


class Standard(Observation, Profile, MultiBoard):
	frame_size = 48


def standard(sections, entries, routes):
	total, redirected = Counter(), Counter()
	for k, kind in ((1000, 1), (7000, 2), (70000, 2)):
		for data in (None, VALID):
			fs, _ = card(Independent(sections, entries), k, kind, data)
			blocks = dict(fs.disks[0].blocks)
			boards = []
			for original in (True, False):
				b = Standard(sections, dict(entries), bytes(2048), data is not None)
				b.attach(Volume(k, 1, 0), kind, blocks, False)
				b.request = False
				b.observe(routes, original)
				b.start(0x5a)
				require(b.starts == [0, 0] and b.disk.blocks == blocks)
				boards.append(b)
			match(boards, 1)
			for b in boards:
				b.send(b"M114\n")
				require(b.uart[-1] == b"M114\nok 0\r\n"+panel.POSITION_REPORT)
			compare(boards, "position")
			redirected.update(boards[0].redirects)
			total.update(pairs=1, irqs=len(b.served), before=b.transfers)
	require(routes.calls == {PRINT_SETUP: 6})
	return dict(total, devices=dict(redirected))


class Changed(Observation, ChangeCard):
	frame_size = 40

	@contextmanager
	def monitor(self, fill, routes):
		# The common C board checks that no original pages exist. Only
		# its comparison partner maps the original application. Keep the
		# DMA checks here and permit only the documented control transfers.
		write, reg = self.u.mem_write, self.u.reg_write
		def memory(address, payload):
			require(address >= SRAM)
			if SRAM <= address < SRAM+65536:
				if not self.host_writes:
					require(address == SRAM and payload == bytes([fill])*65536)
					self.host_writes["initial"] += 1
				else:
					self.dma_write(address, len(payload))
			return write(address, payload)

		def register(r, value):
			if r == arm.UC_ARM_REG_PC:
				if self.suspended:
					require(value == self.entries["q5_sdio_irq"] | 1)
				else:
					require(value & 1 and (value & ~1) in (routes.stock["q5_printer_setup"],
						self.entries["q5_tick_count"], routes.resume))
			elif r in REGS[:2]:
				require(self.u.reg_read(arm.UC_ARM_REG_PC) == FLASH+0x16ad4)
				require(value == (PRINT_SETUP if r == REGS[0] else FILE))
			else:
				require(r in (arm.UC_ARM_REG_SP, arm.UC_ARM_REG_LR))
			return reg(r, value)

		with patch.object(self.u, "mem_write", memory), patch.object(self.u, "reg_write", register):
			yield
		require(self.host_writes["initial"] == 1 and not self.calls)


def cold(sections, entries, routes):
	total = Counter()
	for k, fill in panel.CARDS:
		first, _ = profile_volume(sections, entries, k, PROFILE, job=(panel.JOB, b"M115\n"))
		other, _ = profile_volume(sections, entries, k, PROFILE, job=(FRESH, b"M114\n"))
		bad, _ = profile_volume(sections, entries, k, PROFILE)
		bad.blocks[0] = bytes(512)
		for mode, medium in (("same", first), ("changed", other), ("invalid", bad), ("timeout", first)):
			ok = mode in ("same", "changed")
			with ExitStack() as stack:
				boards = []
				for original in (True, False):
					b = Changed(sections, dict(entries), bytes(2048), medium=medium, absent=mode == "timeout")
					b.observe(routes, original)
					b.connect(stack, Panel(panel.KEYS), first, dict(first.blocks), False)
					stack.enter_context(b.monitor(fill, routes) if original else b.watch_memory(fill))
					b.start(fill)
					outputs_off(b)
					require(b.boundary == b.transfers and b.starts == [0, 0, b.boundary])
					require(b.timeouts == int(mode == "timeout") and b.disk.blocks == medium.blocks)
					reads = medium.mount_reads() if ok else ([0] if mode == "invalid" else [])
					require(b.disk.transfers[b.boundary:] == [(False, n, 1, False) for n in reads])
					if ok:
						require(not b.m.read(panel.FATAL) and b.m.read(VOLUMES+4) == VOLUME)
						require(b.m.read(VOLUME, 1) == medium.fat and b.m.read(VOLUME+6, 2) == 2)
					else:
						require(not b.m.read(VOLUME, 1) and not b.m.read(VOLUMES+4))
						require(b.m.read(STATE, 1) == 3 and not b.m.string(SELECTED))
						require(b.m.string(b.m.read(panel.FATAL)) == b"SD startup mount failed")
						require(b.uart[0].endswith(b"Error:SD startup mount failed\r\n"))
					boards.append(b)
				match(boards, int(ok))
				for b in boards:
					if ok:
						name = FRESH if mode == "changed" else panel.JOB
						report(b, b"M20\n", b"Begin file list\r\nQ5.CFG\r\nrobin_nano_config.txt\r\n"
							+name[3:]+b"\r\nEnd file list\r\n")
					else:
						before = len(b.served)
						b.send(b"M32 PRINT.GCO\n")
						require(b.uart[-1] == b"M32 PRINT.GCO\n"+panel.LOCKED and len(b.served) == before)
					require(not b.m.read(FILE) and not b.m.read(LOCKS) and b.disk.blocks == medium.blocks)
					outputs_off(b)
				compare(boards, mode)
				for b in boards:
					report(b, b"M105\n", b"T:0.00 /0 B:0.00 /0 B@:0 @:0\r\n")
					b.check()
				compare(boards, "idle report")
				require(boards[0].host_writes == boards[1].host_writes and not boards[0].calls)
				total.update(pairs=1, ready=int(ok), errors=int(not ok), irqs=len(b.served), mount_reads=len(reads))
	require(routes.calls == {PRINT_SETUP: 12})
	return dict(total)
