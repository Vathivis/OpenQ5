"""Follow the three-second empty directory notice with actual SysTick handlers."""
from contextlib import ExitStack
from struct import pack

from unicorn import arm_const as arm

from display_leveling import PAGE
from display_mapping import POSITION
from display_samples import TICKS
from machine import require
from sd_blocks import LOCKS
from sd_board_browser import (ROOT, BrowserBoard, BrowserPanel, boot, directory, folders, media, paint,
	press, systems_for)
from sd_board_mount import compare, send
from sd_browser_media import BOX, MODELS
from sd_browser_page import NAMES, REVERSE, ROWS
from sd_browser_start import CURSOR, DEPTH, LEVELS, PATH
from sd_open import CFG, SAMPLE
import storage_replies as service


class EmptyBoard(BrowserBoard):
	"""Use the existing board hook at tick_count to enter a scheduled ISR."""
	def connect(self, *args):
		super().connect(*args)
		self.wrap = False
		self.schedule_ticks = []
		self.samples = []
		self.saved_clock = None

	def supply(self, site):
		super().supply(site)
		if site == service.PAGE and not self.m.read(ROWS, 1):
			require(not self.samples and not self.schedule_ticks)
			# Check the last millisecond below the threshold and its successor.
			self.schedule_ticks = [0, 2999, 1]+([1] if self.wrap else [])

	def wait_clock(self, u, pc, width, user):
		if not self.schedule_ticks:
			return super().wait_clock(u, pc, width, user)
		if self.saved_clock is not None:
			require(u.reg_read(arm.UC_ARM_REG_SP) == self.tick_sp-32)
			u.context_restore(self.saved_clock)
			self.interrupts["systick_irq"] += 1
			self.schedule_ticks[0] -= 1
		if not self.schedule_ticks[0]:
			self.schedule_ticks.pop(0)
			self.saved_clock = None
			if self.wrap and not self.samples:
				self.m.write(TICKS, 0xfffffc00)
			self.samples.append(self.m.read(TICKS))
			return
		if self.saved_clock is None:
			require(not u.reg_read(arm.UC_ARM_REG_PRIMASK))
			self.saved_clock = u.context_save()
			self.tick_sp = u.reg_read(arm.UC_ARM_REG_SP)
		u.reg_write(arm.UC_ARM_REG_SP, self.tick_sp-32)
		u.reg_write(arm.UC_ARM_REG_LR, pc | 1)
		u.reg_write(arm.UC_ARM_REG_PC, self.entries["q5_systick_irq"] | 1)


def empty_touch(boards, point, page):
	# The shared touch helper requires exactly 23 ticks on every pass.
	# Here the release also includes the entire application wait loop.
	for i in range(4):
		for b in boards:
			b.m.events.clear()
			if i < 3:
				b.bus.point(*point)
			else:
				b.bus.release()
			before = b.interrupts["systick_irq"]
			for _ in range(23):
				b.interrupt("systick_irq")
			b.respond()
			b.run_to_poll(b.resume)
			elapsed = 23+(3000+int(b.wrap) if i == 3 else 0)
			require(b.interrupts["systick_irq"] == before+elapsed)
			pressed = i in (1, 2)
			require(b.m.read(POSITION+8, 1) == pressed)
			if pressed:
				require((b.m.read(POSITION), b.m.read(POSITION+4)) == point)
			require(sum(e[0] == "touch" for e in b.m.events) == (8 if pressed else 16))
		compare(boards, (point, i))
	for b in boards:
		require(not b.inputs and not b.schedule_ticks and b.saved_clock is None)
		require(b.m.read(PAGE, 1) == page and b.scans == boards[0].scans)
		deltas = [(tick-b.samples[0]) & 0xffffffff for tick in b.samples]
		require(deltas == [0, 2999, 3000]+([3001] if b.wrap else []), deltas)
		require(not b.m.read(LOCKS) and b.chip.access == boards[0].chip.access)
		b.check()
	require(boards[-1].visits["q5_systick_irq"] == boards[-1].interrupts["systick_irq"])


def verify(sections, entries, raw=None, offsets=None):
	vol = media(sections, entries)
	panel = BrowserPanel(sections, entries)
	with ExitStack() as stack:
		boards = boot(stack, systems_for(sections, entries, raw, offsets), panel, vol, EmptyBoard)
		rows = folders(boards)
		visible = rows[5:10]
		paint(boards, (185, 162), service.NEXT, MODELS, 5, visible, 1)
		require(visible[0] == (BOX, None) and directory(boards, BOX, []) == [])
		for b in boards:
			b.inputs.append((service.PAGE, BOX, 0, 0, None))
			for i, entry in enumerate(visible):
				b.inputs.append((service.PAGE, MODELS, 5+i, i, entry))
		empty_touch(boards, (21, 65), 2)
		for b in boards:
			m = b.m
			require(m.string(PATH) == MODELS and m.read(DEPTH, 1) == 1)
			require(m.read(CURSOR) == 10 and m.read(ROWS, 1) == 5 and not m.read(REVERSE, 1))
			require(b.u.mem_read(LEVELS+12, 24) == pack("<III", 5, 9, 1)+bytes(12))
			require([m.string(NAMES+i*200) for i in range(5)] == [name for name, _ in visible])
			require([e[1] for e in m.events if e[0] == "browser-label"] == [name for name, _ in visible])
		root = directory(boards, ROOT, [(CFG, SAMPLE), (MODELS, None)])
		paint(boards, (262, 160), service.PAGE, ROOT, 0, root, 0)
		press(boards, (262, 160), 1)
		send(boards, b"M114\n")
		for b in boards:
			require(b.m.read(PAGE, 1) == 1 and not b.m.read(CURSOR))
			require(b.disk.blocks == vol.blocks and not b.calls)
		board = boards[0]
		return dict(resets=1, serial=2, touches=6, scans=len(board.scans), probes=board.probes,
			wait_ticks=3000, sdio=len(board.served), eeprom=board.chip.access.total())
