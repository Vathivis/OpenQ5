"""Run application menus with a serial flash device driven by MCU register writes."""
from contextlib import contextmanager, ExitStack
from functools import partial
from struct import pack, unpack_from
from unittest.mock import patch

import unicorn as uc

from display_bus import lcd, DATA, PANEL
from display_leveling import MENU, PAGE, UI
from display_panel_linked import (
	DMA, RX, TX, HOME_SMALL, HOME_KEYS, Standalone, board, entry, image_counts, startup, tap, test_flash,
)
from display_resources_linked import PanelResources
from display_samples import SR, DR
from display_storage_test import MEMORY, POOL
from lcd_setup_test import fsmc
from machine import FLASH, SRAM, require

PB_SET, PB_CLEAR, SELECT = 0x40010c10, 0x40010c14, 1 << 12
SETTINGS = (0x4948c, 0x4949c, 0x494ac, 0x494b8, 0x494cc, 0x494e0, 0x494f4, 0x49504)
NORMAL = (0x53bec, 0x53b84, 0x53b9c, 0x53bac, 0x53bbc, 0x53bcc, 0x53bdc)
SELECTED = (0x53b68, 0x53c04, 0x53c20, 0x53c5c, 0x53c34, 0x53c70, 0x53c48)
LABELS = 0x2000bf74
LINE = 0x20001974
MIRROR = 0x20009a28


class SerialFlash:
	"""One simulated PB12 device with command 0xab and 24-bit read command 3."""
	def __init__(self, machine, files):
		self.m = machine
		self.files = files
		self.selected = False
		self.header = bytearray()
		self.transferred = 0

	def chip_select(self, addr, value):
		if not (value & SELECT):
			return
		m = self.m
		if addr == PB_CLEAR:
			require(not self.selected)
			self.selected = True
			self.header.clear()
			self.transferred = 0
			m.feed(SR, [2])
		elif self.selected:
			self.selected = False
			if self.header == b"\xab":
				m.events.append(("wake",))
			else:
				require(len(self.header) == 4 and self.header[0] == 3)
				require(self.transferred == len(self.files[self.address]), hex(self.address), self.transferred)
				m.events.append(("flash", self.address, self.transferred))
			# A final ready-to-send flag is allowed to remain unread.
			require(list(m.inputs.pop(SR)) in ([], [2]))
			require(not m.inputs.pop(DR))

	def exchange(self, value):
		if not self.selected:
			return
		m = self.m
		require(not m.inputs.get(SR) and not m.inputs.get(DR))
		m.feed(SR, (1, 2))
		if len(self.header) < 4:
			self.header.append(value)
			require(self.header[0] in (3, 0xab))
			if len(self.header) == 4:
				self.address = int.from_bytes(self.header[1:], "big")
				require(self.address in self.files, "Unexpected serial flash address", hex(self.address))
				if len(self.files[self.address]) > 32 and m.read(0x20002888):
					# The driver clears the received word once more before DMA.
					m.feed(DR, (0, 0))
					return
			m.feed(DR, [0xff])
			return
		require(value == 0xa5)
		m.feed(DR, [self.files[self.address][self.transferred]])
		self.transferred += 1

	def receive_dma(self, value):
		if not self.selected or not (value & 1):
			return
		m = self.m
		require(len(self.header) == 4 and self.transferred == 0)
		bank = m.banks[0x40000000]
		config, length, peripheral, dest = unpack_from("<4I", bank, RX-0x40000000)
		tx, sent, tx_port, src = unpack_from("<4I", bank, TX-0x40000000)
		payload = self.files[self.address]
		require(config & 1 and tx & 1 and peripheral == tx_port == DR)
		require(length == sent == len(payload) and src == 0x2000288c)
		require(SRAM <= dest < dest+length <= SRAM+65536)
		m.write(dest, payload)
		self.transferred = length
		m.feed(DMA, [1 << 13])
		m.feed(RX+4, [0])
		m.events.append(("dma", self.address, dest, length))

	def port_write(self, cpu, offset, size, value, base):
		self.m.port_write(cpu, offset, size, value, base)
		addr = base+offset
		if addr == PB_SET or addr == PB_CLEAR:
			self.chip_select(addr, value)
		elif addr == DR:
			self.exchange(value)
		elif addr == RX:
			self.receive_dma(value)

	@contextmanager
	def attach(self):
		# Unicorn 2.1.4 changes a subsequent GPIO store if a memory hook
		# watches the predicated PB14 setup write. Use the existing MMIO
		# path instead. The machine retains its register bank and trace.
		cpu, base = self.m.cpu, 0x40000000
		size = len(self.m.banks[base])
		cpu.mem_unmap(base, size)
		cpu.mmio_map(base, size, self.m.port_read, base, self.port_write, base)
		try:
			yield
			require(not self.selected)
		finally:
			cpu.mem_unmap(base, size)
			cpu.mmio_map(base, size, self.m.port_read, base, self.m.port_write, base)


@contextmanager
def substitute(pair, handlers):
	with ExitStack() as cleanup:
		for m in pair.machines:
			cleanup.callback(m.cpu.ctl_flush_tb)
			for name, callback in handlers.items():
				key = "q5_"+name
				require(key not in m.handlers)
				addr = entry(pair, m, key)
				m.handlers[key] = callback
				cleanup.callback(m.handlers.pop, key)
				hook = m.cpu.hook_add(uc.UC_HOOK_CODE, m.service, key, addr, addr)
				cleanup.callback(m.cpu.hook_del, hook)
			m.cpu.ctl_flush_tb()
		yield


@contextmanager
def panel(pair, keys, data=None, files=None, orientation=0):
	startup(pair)
	resources = PanelResources(pair.rewrite, pair.entries)
	extra = {FLASH+0x25884: b"%d/%d\0", FLASH+0x2582c: b"%u\0"}
	extra.update(data or {})
	icons = [(name, 32, 35) for name in HOME_SMALL]
	icons.extend((name, 78, 104) for name in dict.fromkeys(HOME_KEYS+keys))
	directory = test_flash(extra, icons, orientation)
	directory.update(files or {})
	with fsmc(pair), lcd(pair), ExitStack() as cleanup:
		for m in pair.machines:
			cleanup.enter_context(resources.attach(m, original=m is not pair.rewrite, extra=extra))
			cleanup.enter_context(SerialFlash(m, directory).attach())
		with board(pair):
			boot(pair)
			yield resources


def boot(pair):
	pair.feed(DATA, (0xa55a, 0xffff, 0, 0, 0x93, 0x41))
	with ExitStack() as timeouts:
		for m in pair.machines:
			start = partial(m.cpu.emu_start, timeout=30000000)
			timeouts.enter_context(patch.object(m.cpu, "emu_start", start))
		require(pair.call("main", results=1, limit=0) == 0)
	for m in pair.machines:
		m.cpu.ctl_flush_tb()
	m = pair.machines[0]
	require(m.read(PANEL, 2) == 0x9341 and m.read(PAGE, 1) == 1)
	require(m.events.count(("wake",)) == 1 and m.events[-1] == ("main_loop",))
	bands = [e for e in m.events if e[0] == "dma" and e[3] == 15360]
	require(bands == [("dma", 0x9000+i*15360, 0x200028b8, 15360) for i in range(10)])
	image_counts(m, 0, 3, 32*35)
	require(pair.call("gui_pump", results=1, limit=5000000) == 1)
	image_counts(m, 3, 4, 78*104)


def selected_language(m, selected, resources):
	require(m.read(UI+0x84, 1) == m.read(MIRROR+0x608, 1) == selected)
	require(("nv", 0x608, bytes([selected])) in m.events)
	for index, token in resources.catalog[selected].items():
		require(m.read(0x2000aa4c+4*index) == token)
	for i, slot in enumerate((1, 2, 3, 7, 5, 4, 6)):
		handle = m.read(LABELS+4+24*slot, 2)
		button = MEMORY+m.read(POOL+20+6*handle, 2)
		active = selected == (1, 2, 3, 12, 7, 6, 10)[i]
		require(m.read(button+80) == FLASH+(SELECTED[i] if active else NORMAL[i]))
		label = m.read(button+72, 2)
		address = MEMORY+m.read(POOL+20+6*label, 2)
		token = m.read(0x2000ac78+4*(0, 1, 2, 4, 3, 6, 5)[i])
		require(label and m.string(address) == resources.labels[token][:-1])


def wake_check(pair):
	# A standalone initialization with a single supplied reply is a control
	# for both GPIO setup and bus ordering with the simulated device attached.
	base = 0x40000000
	initial = [bytes(m.banks[base]) for m in pair.machines]
	pair.feed(SR, (2, 1))
	pair.feed(DR, (0xff,))
	pair.call("spi_init")
	expected = tuple(pair.machines[0].events)
	banks = [bytes(m.banks[base]) for m in pair.machines]
	with ExitStack() as cleanup:
		for m, saved in zip(pair.machines, initial):
			m.banks[base][:] = saved
			cleanup.enter_context(SerialFlash(m, {}).attach())
		pair.call("spi_init")
		for m, saved, bank in zip(pair.machines, initial, banks):
			require(m.events.count(("wake",)) == 1)
			require(tuple(e for e in m.events if e[0] != "wake") == expected)
			require(m.banks[base] == bank)
			m.banks[base][:] = saved


def exercise(pair):
	wake_check(pair)
	def store(m, offset, p, count, *_):
		m.events.append(("nv", offset, bytes(m.cpu.mem_read(p, count))))
		return 0

	keys = SETTINGS+NORMAL+SELECTED+(0x53b58, 0x53e58)
	files = {0x111a+i*204: f"Test {i+1}".encode().ljust(201, b"\0") for i in range(3)}
	with panel(pair, keys, files=files) as resources, substitute(pair, {"nv_write": store}):
		m = pair.machines[0]
		tap(pair, 180, 125)
		require(m.read(PAGE, 1) == 12)
		tap(pair, 180, 60)
		require(m.read(PAGE, 1) == 16)
		for index, selected in enumerate((1, 2, 3, 7, 10, 6, 12)):
			tap(pair, 30+80*(index%4), 60+105*(index//4))
			selected_language(m, selected, resources)
		tap(pair, 265, 160)
		require(m.read(PAGE, 1) == 12)
		tap(pair, 110, 160)
		require(m.read(PAGE, 1) == 17)
		reads = [e for e in m.events if e[0] == "dma" and e[2] == LINE]
		require(reads == [("dma", address, LINE, 201) for address in files])
		require(m.cpu.mem_read(LINE, 201) == bytes(201))
		tap(pair, 265, 160)
		require(m.read(PAGE, 1) == 12)
		tap(pair, 265, 160)
		require(m.read(PAGE, 1) == 1 and m.read(MENU+0x32, 1) == 0)
		require(m.read(UI+0x84, 1) == 12 and pair.call("gui_pump", results=1) == 0)


def verify(pair):
	pair.reset()
	exercise(pair)


def self_test(sections, entries):
	panel = Standalone(sections, entries)
	exercise(panel)
	return panel.count
