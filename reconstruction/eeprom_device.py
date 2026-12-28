"""EEPROM model for the PB6/PB7 bit-banged bus used at reset."""
from collections import Counter
from contextlib import contextmanager

from machine import require
from nv_bus import CLOCK, CONFIG, INPUT, OUTPUT, bits


class EEPROM:
	"""Decode address selection, repeated START, ACK and individual byte cycles."""
	def __init__(self, machine, image):
		require(len(image) == 2048)
		self.m, self.image = machine, image
		self.clock = self.data = 1
		self.stage = "idle"
		self.output = []
		self.incoming = []
		self.access = Counter()

	def change_data(self, value):
		if self.clock and value != self.data:
			if value == 0:
				if self.stage == "data":
					# The first high clock precedes a repeated START.
					require(self.output == [1])
					self.output.clear()
					self.stage = "select"
				else:
					require(self.stage == "idle" and not self.output, self.stage)
					self.stage = "page"
			else:
				require(self.stage == "stop" and not self.incoming and not self.output)
				self.stage = "idle"
		self.data = value

	def command(self, value):
		self.incoming = [0]  # Successful ACK from the device.
		if self.stage == "page":
			require(value & 0xf1 == 0xa0, hex(value))
			self.address = (value & 14) << 7
			self.stage = "offset"
		elif self.stage == "offset":
			self.address += value
			self.stage = "data"
		elif self.stage == "select":
			require(value == 0xa1)
			self.incoming += bits(self.image[self.address])
			self.access["read", self.address] += 1
			self.stage = "nack"
		else:
			require(self.stage == "data", self.stage)
			self.image[self.address] = value
			self.access["write", self.address] += 1
			self.stage = "stop"

	def change_clock(self, value):
		# Each input is sampled exactly once while PB6 is high.
		require(not self.m.inputs.get(INPUT))
		if value and not self.clock and self.stage != "idle":
			bank = self.m.banks[0x40000000]
			mode = bank[CONFIG-0x40000000+3] >> 4
			if self.incoming:
				require(mode == 8)
				self.m.feed(INPUT, [self.incoming.pop(0)])
			else:
				require(mode == 3)
				if self.stage == "nack":
					require(self.data == 1)
					self.stage = "stop"
				elif self.stage == "stop":
					require(self.data == 0)
				else:
					self.output.append(self.data)
					if len(self.output) == 8:
						self.command(sum(bit << (7-i) for i, bit in enumerate(self.output)))
						self.output.clear()
		self.clock = value

	def port_write(self, cpu, offset, size, value, base):
		self.m.port_write(cpu, offset, size, value, base)
		if base+offset == CLOCK:
			self.change_clock(value)
		elif base+offset == OUTPUT:
			self.change_data(value)

	@contextmanager
	def attach(self):
		cpu, base = self.m.cpu, 0x42000000
		length = len(self.m.banks[base])
		cpu.mem_unmap(base, length)
		cpu.mmio_map(base, length, self.m.port_read, base, self.port_write, base)
		try:
			yield self
			require(self.stage == "idle" and not self.incoming and not self.output)
			require(not self.m.inputs.get(INPUT))
		finally:
			cpu.mem_unmap(base, length)
			cpu.mmio_map(base, length, self.m.port_read, base, self.m.port_write, base)
