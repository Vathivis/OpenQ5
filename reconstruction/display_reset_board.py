"""Exercise the display hardware model with the shared board reset test."""
from collections import Counter
from contextlib import contextmanager, ExitStack
from struct import pack, unpack
from types import SimpleNamespace

from board_devices import Devices
from board_link import PANEL as PANEL_HOOKS, PRINT_POLL, compare
from display_bus import lcd, DATA, PANEL
from display_flash_linked import SerialFlash, NORMAL, SELECTED, SETTINGS
from display_leveling import PAGE, UI
from display_mapping import CAL, POSITION
from display_panel_linked import HOME_SMALL, HOME_KEYS, TOOL_KEYS, image_counts, sample, test_flash
from display_resources_linked import PanelResources
from display_samples import SR, DR, TICKS
from lcd_setup_test import fsmc
from machine import FLASH, Machine, require


class TouchFlash(SerialFlash):
	"""PA7 selects the touch converter. PB12 selects the flash on the same SPI port."""
	def __init__(self, machine, files):
		super().__init__(machine, files)
		self.touch = None
		self.raw = (0, 0)
		self.axis = 0

	def point(self, x, y):
		x0, x1, y0, y1 = unpack("<4I", self.m.cpu.mem_read(CAL, 16))
		self.raw = (sample(x, 319, x0, x1), sample(240-y, 239, y0, y1))

	def release(self):
		self.raw = (0, 0)

	def port_write(self, cpu, offset, size, value, base):
		super().port_write(cpu, offset, size, value, base)
		address = base+offset
		if address == 0x40010814 and value & 0x80:
			require(self.touch is None and not self.selected)
			self.touch = []
			self.m.feed(SR, (2, 1)*3)
			word = 0x8005 | (self.raw[self.axis] << 3)
			self.m.feed(DR, (0xe1, word >> 8, word & 255))
		elif address == DR and self.touch is not None:
			require(not self.selected)
			self.touch.append(value)
		elif address == 0x40010810 and value & 0x80 and self.touch is not None:
			require(self.touch == [0x90+0x40*self.axis, 0, 0], self.touch)
			require(not self.m.inputs.pop(SR) and not self.m.inputs.pop(DR))
			self.m.events.append(("touch", self.axis, self.raw[self.axis]))
			self.axis ^= 1
			self.touch = None


class PanelDevice:
	"""Attach all display resources to a machine before the reset handler."""
	def __init__(self, sections, entries, orientation=0):
		self.resources = PanelResources(Machine(sections, {}), entries)
		self.extra = {FLASH+0x25884: b"%d/%d\0", FLASH+0x2582c: b"%u\0", FLASH+0x254c8: b"%u\0"}
		icons = [(name, 32, 35) for name in HOME_SMALL]
		keys = HOME_KEYS+TOOL_KEYS+(0x49b2c,)+SETTINGS+NORMAL+SELECTED+(0x53b58,)
		icons.extend((name, 78, 104) for name in keys)
		self.files = test_flash(self.extra, icons, orientation)
		# The shared board supplies an initialized configuration marker.
		self.files.update({0: pack("<I", 0xaa558761), 0x600000: bytes(4)})

	@contextmanager
	def attach(self, machine, *, original=False):
		pair = SimpleNamespace(machines=(machine,))
		with fsmc(pair), lcd(pair), self.resources.attach(machine, original=original, extra=self.extra):
			device = TouchFlash(machine, self.files)
			with device.attach():
				yield device
				require(device.touch is None and not device.axis)


class DisplayBoard(Devices):
	"""Use the touch and flash device together. Keep the byte-level EEPROM."""
	devices = ("nv_read", "nv_write")


@contextmanager
def reset(panel, sections, entries, raw, offsets, image, fill):
	boards = [DisplayBoard(sections, entries, image, True)]
	if raw is not None:
		stock = {name: FLASH+off for name, off in offsets.items()}
		boards.insert(0, DisplayBoard(None, stock, image, True, raw))
	with ExitStack() as stack:
		for b in boards:
			b.bus = stack.enter_context(panel.attach(b.m, original=b.original))
			b.start(fill)
		compare(boards, "panel boot")
		b = boards[-1]
		m = b.m
		require(m.read(PANEL, 2) == 0x9341 and m.read(PAGE, 1) == 1)
		require(m.events.count(("wake",)) == 1)
		require(b.visits["q5_spi_read"] == sum(e[0] == "flash" for e in m.events))
		for name in PANEL_HOOKS:
			require(b.visits["q5_"+name] == 1)
		image_counts(m, 0, 3, 32*35)
		for b in boards:
			b.send(b"M115\n")
		compare(boards, "first home paint")
		image_counts(m, 3, 4, 78*104)
		yield boards


def touch(boards, x, y, page):
	for index in range(4):
		for b in boards:
			b.m.events.clear()
			if index < 3:
				b.bus.point(x, y)
			else:
				b.bus.release()
			before = b.m.read(TICKS)
			for _ in range(23):
				b.interrupt("systick_irq")
			b.respond()
			b.run_to_poll(b.resume)
			require(b.m.read(TICKS) == before + 23)
		compare(boards, (x, y, index))
		m = boards[-1].m
		pressed = index in (1, 2)
		require(sum(e[0] == "touch" for e in m.events) == (8 if pressed else 16))
		require(m.read(POSITION+8, 1) == pressed)
		if pressed:
			require(m.read(POSITION) == x and m.read(POSITION+4) == y)
	require(m.read(PAGE, 1) == page, "after release", x, y, m.read(PAGE, 1), page)


def language(board, panel, value):
	require(board.m.read(UI+0x84, 1) == board.eeprom[0x608] == value)
	for index, token in panel.resources.catalog[value].items():
		require(board.m.read(0x2000aa4c+4*index) == token)


def verify(sections, entries, raw=None, offsets=None, update=False):
	panel = PanelDevice(sections, entries)
	visits, interrupts = Counter(), Counter()
	with reset(panel, sections, entries, raw, offsets, bytes(2048), 0x5a) as boards:
		b = boards[-1]
		require(b.calls["nv_write"] == 335)
		language(b, panel, 3)
		touch(boards, 110, 125, 31)
		# The default configuration selects the manual leveling icon.
		image_counts(b.m, 7, 4, 78*104)
		image_counts(b.m, 12, 4, 78*104)
		touch(boards, 260, 165, 1)
		touch(boards, 180, 125, 12)
		touch(boards, 180, 60, 16)
		touch(boards, 30, 60, 16)
		require(b.calls["nv_write"] == 336 and ("nv_write", 0x608, b"\x01") in b.m.events)
		language(b, panel, 1)
		image = bytes(b.eeprom)
		checks = b.stages.count(PRINT_POLL)
		visits.update(b.visits)
		interrupts.update(b.interrupts)
	# A fresh machine receives only the saved EEPROM and the same peripherals.
	with reset(panel, sections, entries, raw, offsets, image, 0xff) as boards:
		b = boards[-1]
		require(b.calls["nv_write"] == 0 and b.eeprom == image)
		language(b, panel, 1)
		touch(boards, 180, 125, 12)
		touch(boards, 180, 60, 16)
		touch(boards, 265, 160, 12)
		touch(boards, 265, 160, 1)
		language(b, panel, 1)
		require(b.calls["nv_write"] == 0)
		visits.update(b.visits)
		interrupts.update(b.interrupts)
		return dict(starts=2, commands=2, states=checks+b.stages.count(PRINT_POLL),
			interrupts=interrupts, visits=visits)


def verify_board(sections, entries, raw=None, offsets=None):
	return verify(sections, entries, raw, offsets)["states"]
