"""Exercise board display startup and navigation with generated serial flash and panel data."""
from contextlib import contextmanager, ExitStack
from functools import partial
from struct import pack, unpack, unpack_from
from unittest.mock import patch

import unicorn as uc

from display_assets_test import BUFFER
from display_bus import lcd, DATA, PANEL
from display_confirm import ACTIONS
from display_leveling import MENU, PAGE, UI
from display_mapping import CAL, POSITION
from display_print_test import ACTIVE, BED, BED_TARGET, SENSORS, TOOLS
from display_samples import TICKS, SR, DR, point
from lcd_setup_test import fsmc
from machine import FLASH, Machine, REGS, SRAM, require

DMA = 0x40020000
RX, TX = DMA+0x44, DMA+0x58
DIRECTION = 0x104e
TOOL, PLATE = SRAM+0xe600, SRAM+0xe700
HOME_SMALL = (0x258e4, 0x25904, 0x2588c)
HOME_KEYS = (0x25950, 0x25920, 0x25930, 0x2593c)
TOOL_KEYS = (0x49ad8, 0x49ae8, 0x49af8, 0x49b04, 0x49b14, 0x49b40, 0x49b58, 0x49b68)
HOME_LABELS = (0xab24, 0xab28, 0xab34, 0xab44, 0xab48, 0xab50)
TOOL_LABELS = (0xab38, 0xab28, 0xab2c, 0xab30, 0xab40, 0xabd4, 0xab4c, 0xaaac)
SERVICES = ("sd_init", "nv_read", "config_init", "derive_config", "load_axis_settings",
	"assign_adc_channels", "init_heater_channels", "serial_start", "output", "printer_setup",
	"wifi_startup", "load_resume_file", "main_loop", "home_axes", "report_position")


def invoke(machine, entry, args=(), results=0, limit=500000):
	registers = [0x94940000+i*13 for i in range(13)]
	ret = machine.run(entry, args, registers, results, limit, 0)
	return ret[0] if results == 1 else ret


class Standalone:
	"""One C machine with the same input methods as the comparison harness."""
	def __init__(self, sections, entries):
		self.rewrite = Machine(sections, {})
		self.machines = (self.rewrite,)
		self.entries = entries
		self.count = 0
		self.write = self.rewrite.write
		self.feed = self.rewrite.feed

	def call(self, name, *args, results=0, limit=500000):
		value = invoke(self.rewrite, self.entries["q5_"+name], args, results, limit)
		self.count += 1
		return value


def entry(pair, machine, key):
	if machine is pair.rewrite:
		return pair.entries[key]
	return FLASH+pair.offsets[key]


def startup(pair):
	# Derive the initial RAM with C alone. The common reset tests separately
	# compare it with the original state before the unmapped constructor.
	m = pair.rewrite
	invoke(m, pair.entries["q5_load_runtime"], (0,))
	pair.write(SRAM, bytes(m.cpu.mem_read(SRAM, 65536)))
	require(m.read(0x20002888) == 1 and m.read(0x20002804, 4) == (104 << 16) | 78)
	require(m.read(0x20002818, 4) == (35 << 16) | 32)
	require(m.read(0x2000282c, 4) == (50 << 16) | 60)


def resources(pair, labels):
	# Resolve label identities using the C translation selector. Only
	# synthetic text is supplied at the selected addresses on either CPU.
	m = pair.rewrite
	saved = bytes(m.cpu.mem_read(SRAM, 65536))
	m.write(UI+0x84, 3, 1)
	invoke(m, pair.entries["q5_language_labels"])
	data = {}
	for i, slot in enumerate(labels):
		token = m.read(SRAM+slot)
		require(token and token % 4 == 0, "No label", hex(slot))
		data[token] = bytes((65+i%26, 0))
	m.write(SRAM, saved)
	data[FLASH+0x25884] = b"%d/%d\0"
	data[FLASH+0x2582c] = b"%u\0"
	# Keep all glyphs outside the 16 KiB DMA buffer and its GUI neighbor.
	table, glyphs = SRAM+0xe000, SRAM+0xe080
	pair.write(table, pack("<IIIHHBBB", glyphs, 0, 0, 32, 126, 4, 5, 1))
	pair.write(glyphs, bytes((i*73+19) & 0xf0 for i in range(95*5)))
	font = pack("<5I4BI", FLASH+0x7282d, FLASH+0x7295f, 0, 0, 0, 5, 5, 1, 1, table)
	for token in (0x691b4, 0x705d0, 0x6ed4c):
		data[FLASH+token] = font
	return data


@contextmanager
def data_pages(pair, data):
	# Read-only pages in the independent machine contain synthetic data only.
	# Restore the original test machine on exit, including assertion failures.
	with ExitStack() as cleanup:
		cpu = pair.rewrite.cpu
		pages = set()
		for address, payload in sorted(data.items()):
			require(FLASH+0x8000 <= address < address+len(payload) <= FLASH+0x74000)
			for base in range(address & ~4095, address+len(payload), 4096):
				if base not in pages:
					cpu.mem_map(base, 4096, uc.UC_PROT_READ)
					cleanup.callback(cpu.mem_unmap, base, 4096)
					pages.add(base)
			for m in pair.machines:
				if m is not pair.rewrite:
					cleanup.callback(m.write, address, bytes(m.cpu.mem_read(address, len(payload))))
				m.write(address, payload)
		yield


def test_flash(data, icons, orientation):
	# The splash consists of ten bands of 24 complete pixel rows. The
	# following images use the actual initialized descriptor dimensions.
	files = {DIRECTION: bytes([orientation]), 0x8000: bytes([len(icons)])}
	for band in range(10):
		files[0x9000+band*15360] = pack("<H", 0x5400+band)*(320*24)
	for i, (name, width, height) in enumerate(icons):
		key = (65+i).to_bytes()
		data[FLASH+name] = key+b"\0"
		files[0x3000+2*i] = key
		files[0x3001+2*i] = b"\0"
		files[0x7000+4*i] = pack("<I", width*height*2)
		files[0x2f000+(i << 14)] = pack("<H", 0x4600+i)*(width*height)
	return files


@contextmanager
def serial_flash(pair, files):
	pending = {}

	def read(cpu, pc, size, m):
		dest, address, count = [cpu.reg_read(reg) for reg in REGS[:3]]
		payload = files[address]
		require(count == len(payload) and m not in pending, hex(address), count)
		require(not m.inputs.get(SR) and not m.inputs.get(DR))
		m.events.append(("flash", address, count))
		if count > 32:
			require(dest == BUFFER and m.read(0x20002888) == 1)
			pending[m] = payload
			m.feed(SR, [2, 1]*4+[2])
			m.feed(DR, bytes(5))
		else:
			m.feed(SR, [2, 1]*(4+count))
			m.feed(DR, bytes(4)+payload)

	def transmit(cpu, kind, addr, size, value, m):
		if not (value & 1):
			return
		payload = pending.pop(m)
		bank = m.banks[0x40000000]
		config, length, peripheral, dest = unpack_from("<4I", bank, RX-0x40000000)
		tx, sent = unpack_from("<2I", bank, TX-0x40000000)
		require(value == config | 1 and length == len(payload) and peripheral == DR and dest == BUFFER)
		require(tx & 1 and sent == length)
		# The two channel enables are separate bus writes. Transfer when
		# RX is enabled after TX. Only the device supplies completion.
		m.write(dest, payload)
		m.feed(DMA, [1 << 13])
		m.feed(RX+4, [0])

	with ExitStack() as cleanup:
		for m in pair.machines:
			pc = entry(pair, m, "q5_spi_read")
			cleanup.callback(m.cpu.hook_del, m.cpu.hook_add(uc.UC_HOOK_CODE, read, m, pc, pc))
			cleanup.callback(m.cpu.hook_del, m.cpu.hook_add(uc.UC_HOOK_MEM_WRITE, transmit, m, RX, RX))
		yield
		require(not pending)

def service(name):
	def call(m, a, b, c, d):
		args = ()
		if name == "nv_read":
			require(a < 2048 and a % 256 == 0 and b == 0x20009a28+a and c == 256)
			m.write(b, bytes(c))
			args = (a,)
		elif name == "config_init":
			m.write(UI+4, pack("<4I", 0x112233, 0xffeedd, 0x182940, 0xddee11))
			m.write(UI+0x84, 3, 1)
			m.write(UI+0xa0, pack("<4I", 17, 8, 41, 79))
			m.write(UI+0xc1, 1, 1)
			m.write(UI+0x1ed, 1, 1)
			m.write(0x2000a44c, 3, 1)
			m.write(TOOLS, 1, 1)
			m.write(BED, 1, 1)
		elif name == "init_heater_channels":
			m.write(ACTIVE, TOOL)
			m.write(SENSORS, pack("<II", TOOL, PLATE))
			m.write(TOOL+56, pack("<ff", 19.5, 210.0))
			m.write(PLATE+8, pack("<f", 22.25))
			m.write(BED_TARGET, pack("<f", 60.5))
		elif name in ("serial_start", "home_axes"):
			args = (a, b, c)
		elif name == "output":
			args = (m.string(a),)
		elif name == "report_position":
			args = (a,)
		m.events.append((name, *args))
		return 0
	return call


@contextmanager
def board(pair):
	with ExitStack() as cleanup:
		for m in pair.machines:
			cleanup.callback(m.cpu.ctl_flush_tb)
			for name in SERVICES:
				key = "q5_"+name
				addr = entry(pair, m, key)
				m.handlers[key] = service(name)
				cleanup.callback(m.handlers.pop, key)
				hook = m.cpu.hook_add(uc.UC_HOOK_CODE, m.service, key, addr, addr)
				cleanup.callback(m.cpu.hook_del, hook)
			m.cpu.ctl_flush_tb()
		yield


def start(pair):
	# The first SPI exchange releases the serial flash from sleep.
	pair.feed(SR, (2, 1))
	pair.feed(DR, (0xff,))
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
	require(m.events[-1] == ("main_loop",))
	require(("output", b"start") in m.events)
	require(m.read(UI+64) == 0x43520000 and m.read(0x20002884, 1) == 0)
	require(m.read(UI+0xb8) == 145 and m.read(UI+0xbc) == 593)
	bands = [e[1] for e in m.events if e[0] == "flash" and e[2] == 15360]
	require(bands == [0x9000+15360*i for i in range(10)])
	pixels = [e[3] for e in m.events if e[:2] == ("write", DATA) and 0x5400 <= e[3] < 0x540a]
	require(len(pixels) == 320*240)
	for band in range(10):
		require(pixels[band*7680:(band+1)*7680] == [0x5400+band]*7680)
	image_counts(m, 0, 3, 32*35)
	require(pair.call("gui_pump", results=1, limit=5000000) == 1)


def image_counts(m, first, count, size):
	counts = [0]*count
	for e in m.events:
		if e[:2] == ("write", DATA):
			i = e[3]-0x4600-first
			if 0 <= i < count:
				counts[i] += 1
	require(counts == [size]*count, first, counts)


def sample(pixel, extent, low, high):
	# Pick the first 12-bit sample in the integer interval for this pixel.
	distance = (pixel*abs(high-low)+extent-1)//extent
	return low+distance if low < high else low-distance


def tap(pair, x, y):
	m = pair.machines[0]
	x0, x1, y0, y1 = unpack("<4I", m.cpu.mem_read(CAL, 16))
	rx = sample(240-y, 239, y0, y1)
	ry = sample(x, 319, x0, x1)
	for i in range(4):
		pair.write(TICKS, m.read(TICKS)+23)
		point(pair, rx if i < 3 else 0, ry if i < 3 else 0)
		pair.call("touch_map")
		require(m.read(POSITION+8, 1) == (i == 2))
		if i == 2:
			require(m.read(POSITION) == x and m.read(POSITION+4) == y)
		busy = pair.call("gui_pump", results=1, limit=9000000)
		require(busy == (i >= 2), x, y, i, busy)


def navigate(pair, orientation):
	m = pair.machines[0]
	bounds = (3836, 400, 3805, 212) if orientation == 0xee else (400, 3836, 212, 3805)
	require(unpack("<4I", m.cpu.mem_read(CAL, 16)) == bounds)
	image_counts(m, 3, 4, 78*104)
	tap(pair, 110, 125)
	require(m.read(PAGE, 1) == 31 and m.cpu.mem_read(MENU, 2) == bytes([1, 31]))
	image_counts(m, 7, 8, 78*104)
	tap(pair, 260, 70)
	require(m.read(ACTIONS, 2) == 1021 and m.read(ACTIONS+40, 2) == 0x100)
	pair.call("poll_ui_event")
	require(m.read(ACTIONS+40, 2) == 0x101)
	require(m.events == [("home_axes", 1, 1, 1), ("report_position", 0x08079ca8)], m.events[:5])
	tap(pair, 260, 170)
	require(m.read(PAGE, 1) == 1 and m.read(MENU+0x32, 1) == 0)
	image_counts(m, 3, 4, 78*104)
	require(pair.call("gui_pump", results=1) == 0)


def exercise(pair, orientation):
	startup(pair)
	data = resources(pair, HOME_LABELS+TOOL_LABELS)
	icons = [(name, 32, 35) for name in HOME_SMALL]
	icons.extend((name, 78, 104) for name in HOME_KEYS+TOOL_KEYS)
	files = test_flash(data, icons, orientation)
	with fsmc(pair), lcd(pair), data_pages(pair, data), serial_flash(pair, files), board(pair):
		start(pair)
		navigate(pair, orientation)


def verify(pair):
	for orientation in (0, 0xee):
		pair.reset()
		exercise(pair, orientation)


def self_test(sections, entries):
	count = 0
	for orientation in (0, 0xee):
		panel = Standalone(sections, entries)
		exercise(panel, orientation)
		count += panel.count
	return count
