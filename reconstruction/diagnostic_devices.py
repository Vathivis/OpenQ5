"""Peripheral models for the standalone diagnostic image. No function stubs."""
from collections import deque
import re
from pathlib import Path

from diagnostic_f103 import check

ADC = 0x40012400
SPI = 0x40003800
PA, PB, PC = 0x40010800, 0x40010c00, 0x40011000
RCC = 0x40021000
ADC_REPLY = b"TYPE 1 ESTIMATES\r\n"
ROOM = b"TOOL 25.0 C  ADC 3912\r\nBED  20.0 C  ADC 3948\r\nok\r\n"


class Sensors:
	def __init__(self, board):
		self.board = board
		self.inputs = {11: 3912, 10: 3948}
		self.samples = []
		self.failed = self.pending = None
		self.touch = {0xd0: 0, 0x90: 0}
		self.commands = []
		self.bytes = deque()
		self.reply = None
		self.stuck = ""
		self.resets = 0

	def reset_spi(self):
		check(self.board.get(PB+12) & 0x1000 and self.board.get(PA+12) & 0x80)
		self.resets += 1
		self.bytes.clear()
		self.reply = None

	def spi_access(self):
		b = self.board
		check(b.get(PB+12) & 0x1000 and not b.get(PA+12) & 0x80, "Wrong SPI select")
		check(b.get(RCC+0x1c) & (1 << 14) and b.get(SPI, 2) == 0x35f, "SPI mode")

	def write(self, addr, width, value):
		b = self.board
		if addr in (ADC, ADC+8, ADC+12, ADC+0x34):
			check(width == 4 and b.get(RCC+0x18) & 0x200 and not b.get(PC) & 0xff)
			if addr == ADC+8 and value:
				check(value in (0x1e0001, 0x5e0001) and b.get(ADC+12) == 63)
				if value & (1 << 22):
					channel = b.get(ADC+0x34)
					check(channel in self.inputs and self.pending is None, "ADC route")
					self.samples.append(channel)
					self.pending = self.inputs[channel]
					self.polls = 0
			if addr == ADC+8 and not value:
				self.pending = None
		elif addr in (SPI, SPI+12):
			check(width == 2)
			if addr == SPI:
				check(value in (0x31f, 0x35f) and b.get(PB+12) & 0x1000)
			else:
				self.spi_access()
				check(self.reply is None, "SPI overrun")
				if not self.bytes:
					check(value in self.touch, "Invalid touch command")
					self.commands.append(value)
					self.bytes.extend((0, *(self.touch[value] << 3).to_bytes(2, "big")))
				else:
					check(value == 0)
				self.reply = self.bytes.popleft()
		else:
			return False
		return True

	def read(self, addr, width):
		b = self.board
		if addr == ADC:
			check(self.pending is not None and width == 4)
			self.polls += 1
			b.put(addr, 2 if self.polls >= 3 and self.failed != len(self.samples) else 0, width)
		elif addr == ADC+0x4c:
			check(self.pending is not None and self.polls >= 3 and self.failed != len(self.samples))
			b.put(addr, self.pending, width)
			self.pending = None
		elif addr == SPI:
			check(width == 2)
		elif addr == SPI+8:
			self.spi_access()
			sr = (2 if self.stuck != "tx" else 0) | (128 if self.stuck == "busy" else 0)
			b.put(addr, sr | int(self.reply is not None and self.stuck != "rx"), width)
		elif addr == SPI+12:
			self.spi_access()
			check(self.reply is not None and width == 2 and self.stuck != "rx")
			b.put(addr, self.reply, width)
			self.reply = None
		else:
			return False
		return True


def endpoints(raw):
	# Derive an independent set of absolute knots from the stock C model.
	src = Path("src/f103/thermal_sensor.c").read_text(encoding="utf-8")
	table = src.split("static const Segment sensor_1[] = {", 1)[1].split("};", 1)[0]
	total = temp = 0
	points = []
	for n, t in re.findall(r"{(\d+), (-?\d+)}", table):
		total += int(n)
		temp += int(t)
		points.append((total, temp))
	check(len(points) == 28 and points[-1] == (4094, -55))
	check(b"".join(x.to_bytes(2, "little")+y.to_bytes(2, "little", signed=True) for x, y in points) in raw)
	return len(points)


def tests(board, raw, names):
	b = board(raw, names)
	b.exchange()
	s = b.sensors
	s.samples.clear()
	check(b.exchange(b"M105\n") == ADC_REPLY+ROOM, bytes(b.tx))
	check(s.samples == [11, 10]*64)
	for tool, bed, expect in (
			(0, 4095, b"TOOL RANGE  ADC 0\r\nBED  RANGE  ADC 4092"),
			(680, 3912, b"TOOL 175.2 C  ADC 680\r\nBED  25.0 C  ADC 3912"),
			(4000, 4016, b"TOOL 3.9 C  ADC 4000\r\nBED  -1.1 C  ADC 4016"),
			(4016, 3763, b"TOOL -1.1 C  ADC 4016\r\nBED  40.0 C  ADC 3760")):
		s.inputs.update({11: tool, 10: bed})
		check(b.exchange(b"M105\n") == ADC_REPLY+expect+b"\r\nok\r\n", bytes(b.tx))
	for failure in (1, 2, 128):
		s.failed = len(s.samples)+failure
		check(b.exchange(b"M105\n") == ADC_REPLY+b"TOOL ADC TIMEOUT\r\nBED  ADC TIMEOUT\r\nok\r\n")
		check(len(s.samples) == s.failed and s.pending is None)
	s.inputs.update({11: 3912, 10: 3948})
	check(b.exchange(b"M105\n") == ADC_REPLY+ROOM)
	for x, y, expected in ((10, 500, b"RELEASED"), (3900, 4085, b"RELEASED"),
			(11, 4084, b"X:11 Y:4084"), (2000, 1040, b"X:2000 Y:1040")):
		s.touch.update({0xd0: x, 0x90: y})
		check(b.exchange(b"TOUCH?\n") == b"TOUCH "+expected+b"\r\nok\r\n")
		check(s.commands[-2:] == [0x90, 0xd0] and b.get(PA+12) & 128)
	for flag in ("tx", "rx", "busy"):
		b = board(raw, names)
		b.exchange()
		b.sensors.stuck = flag
		check(b.exchange(b"TOUCH?\n") == b"TOUCH SPI TIMEOUT\r\nok\r\n")
		check(b.get(PA+12) & 128 and b.get(PB+12) & 0x1000)
		check(b.sensors.resets == 2 and b.sensors.reply is None and not b.sensors.bytes)
		b.sensors.stuck = ""
		b.sensors.touch.update({0xd0: 3555, 0x90: 3210})
		check(b.exchange(b"TOUCH?\n") == b"TOUCH X:3555 Y:3210\r\nok\r\n")
	return dict(knots=endpoints(raw), valid=5, range=1, adc_timeouts=3, touch_groups=4, spi_timeouts=3)
