# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Run DEV-22 linked ARM with a bounded ADC1 / DMA1 channel 1 model."""
from unittest.mock import patch

from unicorn import UC_HOOK_MEM_READ

from diagnostic_devices import ADC, SPI
from diagnostic_f103 import RAM, check
from diagnostic_gpio import B, C, E, RCC
import fast_board_test as fast
from firmware_bench_test import KEY, PRESSED, WATCHDOG
from firmware_f103 import TARGETS, images
from firmware_test import LOCKS, MODE
from relaxed_board_test import Relaxed
from usb_f103 import SLOTS, unpack_slot


IDENTITY = "FIRMWARE_NAME:OpenQ5 F103 DEV-22"
AHB = RCC+0x14
ISR, IFCR, CCR, CNDTR, CPAR, CMAR = range(0x40020000, 0x40020018, 4)
CR1, CR2, SMPR1 = ADC+4, ADC+8, ADC+12
SQR1, SQR2, SQR3, DR = ADC+0x2c, ADC+0x30, ADC+0x34, ADC+0x4c
ADC_DMA, SWSTART = 1 << 8, 1 << 22
EN, TC, HT, TE = 1, 2, 4, 8
FLAGS = TC | HT | TE
HALFWORDS = (1 << 10) | (1 << 8) | (1 << 7)
CHANNELS = (11, 10)*8


class AdcDma:
	def __init__(self, board):
		self.b = board
		self.gated = False
		self.address = 0
		self.records = []
		self.injection = self.fault = ""
		self.inject_window = self.inject_group = None
		self.injected = 0
		self.values = None

	def inject(self, fault, *, window=None, group=None):
		check((window is None) != (group is None))
		self.injection, self.inject_window, self.inject_group = fault, window, group

	def clock(self, value):
		b = self.b
		check(value ^ b.get(AHB) == 1 and value & 0x100, "Unexpected AHB change during DMA", hex(value))
		if value & 1:
			check(not self.gated and b.sensors.pending is None and not b.high and not b.reset_pending)
			check(not b.get(CCR) & EN, "DMA channel left enabled")
			self.gated = True
			self.scan = self.index = self.published = 0
			self.polls = 0
			self.touch = self.reducing = 0
			self.fault = ""
			if self.inject_window == len(self.records) or self.inject_group == len(b.groups):
				self.fault = self.injection
				self.injected += 1
				if self.fault == "touch":
					b.sensors.touch[0xd0], b.sensors.touch[0x90] = PRESSED
			# Retained status from a previous use must be cleared before EN.
			self.flags = HT | TC
		else:
			check(self.gated and not b.get(CCR) and not self.flags and self.scan)
			check(b.get(CR2) == (MODE if self.published == 32 else 0), "ADC not stopped or restored")
			check(not any(b.get(reg) for reg in (ADC, CR1, SQR1, SQR2, SQR3)), "ADC scan state retained")
			self.records.append((self.index, self.published, self.touch, self.reducing, self.fault))
			self.gated = False

	def write(self, addr, width, value):
		b = self.b
		if not (ISR <= addr < ISR+0x400 or self.gated and ADC <= addr <= DR):
			return False
		check(self.gated and width == 4, "DMA accessed without its clock or word width", hex(addr), width)
		if addr == CCR:
			check(value in (0, HALFWORDS, HALFWORDS | EN), "Unexpected channel 1 control", hex(value))
			if value & EN:
				check(b.get(CCR) == HALFWORDS and b.get(CNDTR) == 32 and b.get(CPAR) == DR)
				check(self.address and b.get(CMAR) == self.address and not self.flags)
				check(b.u.mem_read(self.address, 64) == b"\xff"*64, "DMA destination not invalidated")
			elif value:
				check(not b.get(CCR) & EN and not self.flags)
		elif addr == IFCR:
			check(not b.get(CCR) & EN and value == FLAGS, "Invalid DMA flag clear")
			self.flags &= ~value
		elif addr in (CNDTR, CPAR, CMAR):
			check(not b.get(CCR) & EN and not self.flags, "DMA registers changed while active")
			if addr == CMAR:
				self.destination(value)
			else:
				check(value == (32 if addr == CNDTR else DR), "Invalid DMA source or count", hex(addr), value)
		elif addr == CR2:
			if value == MODE | ADC_DMA | SWSTART:
				self.start()
			else:
				check(value in (0, MODE, MODE | ADC_DMA), "Unexpected ADC DMA mode", hex(value))
				if value == MODE | ADC_DMA:
					check(not self.scan and not b.get(CCR) & EN)
		else:
			check(addr in (ADC, CR1, SQR1, SQR2, SQR3), "Unexpected ADC or DMA register write", hex(addr))
			check(not b.get(CCR) & EN)
			if not value or addr == ADC:
				check(not value)
			elif addr == CR1:
				check(value == 1 << 8, "ADC regular scan must use SCAN only")
		return True

	def destination(self, value):
		if self.address:
			check(value == self.address, "DMA changed SRAM destination")
			return
		b = self.b
		slot = next(name for name, origin in SLOTS.items() if b.protected == origin)
		_, symbols = unpack_slot((b.output/(slot+".elf")).read_bytes(), slot)
		check(value%2 == 0 and RAM <= value <= symbols["__bss_end"]-64, "DMA destination is not in BSS", hex(value))
		self.address = value
		b.u.hook_add(UC_HOOK_MEM_READ, self.read_buffer, begin=value, end=value+63)

	def start(self):
		b = self.b
		check(b.get(RCC+0x18) & 512 and not b.get(C) & 255, "ADC1 pins or clock changed")
		check(b.get(SMPR1) == (45 if b.fast else 63), "Unexpected ADC sample time")
		check(b.get(CR1) == 1 << 8 and b.get(CR2) == MODE | ADC_DMA and b.get(CCR) == HALFWORDS | EN)
		check(self.scan in (0, 1) and self.published == self.scan*16 and self.index == self.scan*16)
		check(b.get(CNDTR) == 32-self.index and self.flags == (HT if self.scan else 0))
		sequence = b.get(SQR1)
		check(sequence >> 20 == 15, "ADC rank count changed", hex(sequence))
		channels = tuple(reg >> (5*i) & 31
			for reg, count in ((b.get(SQR3), 6), (b.get(SQR2), 6), (sequence, 4)) for i in range(count))
		check(channels == CHANNELS, "Unexpected ADC scan order", channels)
		self.scan += 1
		self.polls = 0
		if self.fault == ("stale half" if self.scan == 1 else "stale complete"):
			# A completion flag alone cannot authorize either half.
			self.flags |= HT if self.scan == 1 else TC

	def progress(self):
		b = self.b
		if not self.scan or self.index >= self.scan*16 or self.flags & TE:
			return
		flag = HT if self.scan == 1 else TC
		if self.flags & flag:
			return
		check(b.get(CCR) == HALFWORDS | EN and b.get(CR2) & ADC_DMA, "Conversion without an active DMA request")
		last = self.index%16
		if last == 8 and self.fault == ("timeout first" if self.scan == 1 else "timeout second"):
			return
		if last == 8 and self.fault == ("transfer first" if self.scan == 1 else "transfer second"):
			self.flags |= TE
			b.put(CCR, HALFWORDS, 4)
			return
		if last == 0:
			b.put(CR2, MODE | ADC_DMA, 4)  # Hardware clears SWSTART when conversion starts.
		channel = CHANNELS[last]
		b.sensors.samples.append(channel)
		offset = b.sensors.offsets[b.get(SMPR1) if b.sensors.cleared == 4 else 0]
		value = b.sensors.glitches.get(len(b.sensors.samples), b.sensors.inputs[channel]+offset)
		if self.values is not None:
			value = self.values[self.index]
		if self.fault == "low rail" and self.index == 0:
			value = 3
		if self.fault == "high rail" and self.index == 31:
			value = 4092
		b.put(DR, value, 4)
		if not (self.fault == "missing word" and self.index == 31):
			b.put(self.address+2*self.index, value, 2)
		self.index += 1
		b.put(CNDTR, 32-self.index, 4)
		if self.index == self.scan*16:
			self.flags |= flag
			if self.fault == "error with complete" and self.scan == 2:
				self.flags |= TE
				b.put(CCR, HALFWORDS, 4)

	def read(self, addr, width):
		b = self.b
		if self.gated and ADC <= addr <= DR:
			check(False, "CPU polled ADC during DMA", hex(addr))
		if not ISR <= addr < ISR+0x400:
			return False
		check(self.gated and width == 4 and addr in (ISR, CCR, CNDTR), "Unexpected DMA read", hex(addr), width)
		if addr == ISR:
			check(1 <= self.scan <= 2)
			self.polls += 1
			check(self.polls <= 4096, "Unbounded DMA completion wait")
			self.progress()
			b.put(ISR, self.flags | int(bool(self.flags)), 4)
		if addr == CNDTR and self.flags == (HT if self.scan == 1 else HT | TC):
			if b.get(CNDTR) == 32-self.scan*16:
				self.published = self.scan*16
		return True

	def read_buffer(self, u, access, addr, width, value, context):
		index = (addr-self.address)//2
		check(self.gated and width == 2 and addr%2 == 0 and index < self.published, "DMA data read before completion", index)
		if index < 16 and self.scan == 2 and self.index < 32:
			self.reducing += 1

	def spi_write(self):
		if self.gated and self.scan == 1 and self.index < 16:
			self.touch += 1
			self.progress()


class DmaGuard(fast.FastGuard):
	def write(self, addr, value):
		b = self.board
		if addr == AHB and (value | b.get(AHB)) & 1:
			b.dma.clock(value)
			return super().write(addr, value & ~1)
		if b.dma.gated:
			check(addr not in (B+16, E+16), "Motor write during DMA", hex(addr))
		super().write(addr, value)


class Board(Relaxed):
	release_id = "dev-22"
	output = TARGETS[22][0]

	def __init__(self, *args, **kwargs):
		super().__init__(*args, **kwargs)
		self.dma = AdcDma(self)
		self.guard = DmaGuard(self)

	def read(self, u, access, addr, width, value, context):
		if self.dma.read(addr, width):
			return
		super().read(u, access, addr, width, value, context)

	def write(self, u, access, addr, width, value, context):
		if self.dma.write(addr, width, value):
			return
		if addr == KEY:
			check(not self.dma.gated, "Watchdog write during DMA")
		if addr == CR2 and value & SWSTART:
			check(not self.dry and self.watch != WATCHDOG, "Polling conversion inside a DMA scan")
		super().write(u, access, addr, width, value, context)
		if addr == SPI+12:
			self.dma.spi_write()

	def dma_idle(self):
		check(not self.dma.gated and not self.get(AHB) & 1 and not self.get(CCR) & EN)
		check(not self.heat and not self.erase and not self.program)
		self.guard.check_idle()

	def windows(self, expected, *, touch=6):
		check(len(self.dma.records) == expected, len(self.dma.records), expected)
		check(all(r == (32, 32, touch, 18, "") for r in self.dma.records), self.dma.records[:2])


def locked(image, slot):
	b = fast.fixture(image, slot)
	before = len(b.sensors.samples)
	b.expect("BENCH SENSE", "CHECKING LOCKED", "SAMPLING LOCKED",
		"WINDOWS 160 SINGLE 0 MAXUS 250 D10 11 SLOW 0 LATE 0 LAGUS 0 GUARD OK", "ok")
	check(b.sensors.samples[b.dry_start:b.dry_end] == [11, 10]*(160*16) and b.dry_start >= before+128)
	b.windows(160)
	b.dma_idle()
	b.expect("STATUS", LOCKS, "ok")
	check(not b.watch and not b.enabled and not b.edges and not b.directions)
	b = fast.fixture(image, slot)
	rows = b.send()
	check(rows == ["CHECKING LOCKED", *b.watch_clock_report, "WINDOWS 160 SINGLE 0 MAXUS 350 D10 11 SLOW 0 LATE 0 LAGUS 0 GUARD OK",
		"DONE TIMER 0 LOCKED RESET"], rows)
	b.windows(160)
	b.dma_idle()
	fast.disarmed(b)
	print("PASS", slot, "locked SENSE and WATCH, 160 DMA windows with touch and reduction overlap", flush=True)


def diagnostic(image):
	b = fast.fixture(image, "A")
	check(not b.dma.records)
	b.dma.values = tuple(v for i in range(16) for v in (3803+19*i, 4023-17*i))
	first, second = (sum(v//4 for v in b.dma.values[i::2])//4 for i in (0, 1))
	start = len(b.sensors.samples)
	b.expect("ADC DMA?", f"DMA PAIRS:16 TOOL:{first} BED:{second}", "ok")
	b.windows(1, touch=0)
	check(b.sensors.samples[start:] == [11, 10]*16)
	b.dma_idle()
	start = len(b.sensors.samples)
	rows = b.command("ADC?")
	check(rows[-1] == "ok" and b.sensors.samples[start:] == [11, 10]*192+[17]*33+[11, 10]*64, rows)
	b.windows(1, touch=0)
	b.dma.values = (4, 4091)*16
	b.expect("ADC DMA?", "DMA PAIRS:16 TOOL:4 BED:4088", "ok")
	b.windows(2, touch=0)
	b.dma.inject("missing word", window=2)
	b.expect("ADC DMA?", "ADC RAIL", "Error:ADC DMA failed")
	b.expect("ADC DMA?", "DMA PAIRS:16 TOOL:4 BED:4088", "ok")
	b.dma.inject("timeout second", window=4)
	b.expect("ADC DMA?", "ADC DMA", "Error:ADC DMA failed")
	b.expect("ADC DMA?", "ADC FAULT", "Error:ADC DMA failed")
	check(b.dma.injected == 2 and len(b.dma.records) == 5)
	b.dma_idle()
	print("PASS mixed and boundary values, rail recovery, transfer fault latch, 64-pair and VREF polling", flush=True)


def failures(image):
	for fault, reason, progress in (("timeout first", "ADC DMA", (8, 0)), ("timeout second", "ADC DMA", (24, 16)),
			("transfer first", "ADC DMA", (8, 0)), ("transfer second", "ADC DMA", (24, 16)),
			("stale half", "ADC DMA", (0, 0)), ("stale complete", "ADC DMA", (16, 16)),
			("error with complete", "ADC DMA", (32, 16)), ("missing word", "ADC RAIL", (32, 32)),
			("low rail", "ADC RAIL", (32, 32)), ("high rail", "ADC RAIL", (32, 32))):
		b = fast.fixture(image, "A")
		b.dma.inject(fault, window=1)
		rows = b.send()
		check(rows[-1] == "ABORT TIMER 0 LOCKED RESET", fault, rows)
		check(rows[-2].startswith("WINDOWS 1 ") and rows[-2].endswith(" GUARD "+reason), fault, rows)
		check(b.dma.injected == 1 and len(b.dma.records) == 2 and not b.enabled and not b.directions)
		check(b.dma.records[-1][:2] == progress, fault, b.dma.records[-1])
		b.dma_idle()
		fast.disarmed(b)
	print("PASS locked DMA faults at either half, stale flags/data, TEIF priority and raw rail boundaries", flush=True)


def active(image):
	for fault, reason in (("transfer second", "ADC DMA"), ("timeout second", "ADC DMA"), ("missing word", "ADC RAIL"),
			("high rail", "ADC RAIL"), ("touch", "PANEL")):
		b = fast.fixture(image, "A", "LOWER", "dma fault")
		b.distance = [146, 88, 62]
		b.dma.inject(fault, group=64)
		rows = b.send(budget=170000000)
		check(rows[-1] == "ABORT GROUPS 64 LOCKED RESET", fault, rows)
		check(rows[-2].endswith(" GUARD "+reason) and b.dma.injected == 1, fault, rows)
		check(len(b.groups) == 64 and len(b.edges) == 256 and len(b.enabled) == 2)
		b.dma_idle()
		fast.disarmed(b)
	b, rows = fast.motion(image, "A", "late active")
	check(len(b.groups) == 64 and rows[-1] == "ABORT GROUPS 64 LOCKED RESET", rows)
	check(" MAXUS 1251 " in rows[-2] and rows[-2].endswith(" GUARD FAST SAMPLE TIME"), rows)
	b.dma_idle()
	print("PASS DMA and panel faults and a 1251 us overrun prevent pulse group 65", flush=True)


def verify(image):
	with patch.object(fast, "Fast", Board), patch.object(fast, "IDENTITY", IDENTITY):
		for slot in ("A", "B"):
			locked(image, slot)
		diagnostic(image)
		failures(image)
		active(image)
		from relaxed_board_test import home
		home(image)


if __name__ == "__main__":
	verify(images(revision=22))
