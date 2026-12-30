"""Check the read-only settings transaction at the PB6/PB7 wires."""
from collections import Counter
from struct import pack, pack_into, unpack
import math

from diagnostic_f103 import check
from diagnostic_test import GPIOB
from firmware_f103 import OUT
from machine import Machine, SRAM
from usb_f103 import PREFIX, SLOTS, unpack_slot

CLOCK, DATA = 64, 128


def image():
	e = bytearray(2048)
	e[0], e[105] = 1, 16
	for addr, values in ((3, (80, 80, 80)), (27, (30, 30, 30)), (145, (105, 105, 210.45)),
			(200, (367,)), (800, (-0.25, 0.125, 18.375)), (881, (215, 106.7)),
			(901, (210, 330, 90)), (913, (-0.01, 0, 0.01)), (925, (105,)),
			(933, (0, 0.1, -0.2)), (1024, (5,))):
		pack_into("<"+"f"*len(values), e, addr, *values)
	pack_into("<hhh", e, 893, -16, 0, 8)
	e[0x66c], e[0x670], e[0x678], e[0x6ac] = 3, 1, 1, 1
	for addr in (0x6b8, 0x6bc, 0x6c0):
		e[addr] = 1
	e[104] = sum(e[:1100]) & 255
	return e


class ReadOnlyBus:
	def __init__(self, owner):
		self.owner = owner
		self.bytes = image()
		self.pins = CLOCK | DATA
		self.state = "idle"
		self.replies = self.starts = self.stops = self.bits = self.value = 0
		self.addresses = Counter()
		self.low = self.busy = False
		self.unstable = self.nack = None

	def select(self, value):
		if self.state == "block":
			check(value & 0xf1 == 0xa0, "Unexpected I2C device", value)
			self.device = value
			return "address"
		if self.state == "address":
			self.offset = ((self.device & 14) << 7) + value
			return "restart"
		check(self.state == "select" and value == self.device+1, "Read direction lost")
		return "read"

	def raise_clock(self, high):
		if self.state in ("block", "address", "select"):
			self.value = self.value*2+high
			self.bits += 1
			if self.bits == 8:
				self.after_ack = self.select(self.value)
				self.value = self.bits = 0
				self.state = "ack"
		elif self.state == "ack":
			check(high, "Master drove ACK")
			self.replies += 1
			self.low = self.replies != self.nack
			self.state = self.after_ack if self.low else "end"
		elif self.state == "restart":
			check(high, "Expected repeated START")
			self.state = "restart_high"
		elif self.state == "read":
			check(high, "Master drove data during read")
			v = self.bytes[self.offset]
			if self.offset == self.unstable and self.addresses[self.offset]:
				v ^= 1
			self.low = not v & (128 >> self.bits)
			self.bits += 1
			if self.bits == 8:
				self.addresses[self.offset] += 1
				self.state = "more"
				self.bits = 0
		elif self.state == "more":
			if high:
				self.state = "end"
			else:
				check(self.offset & 255 != 255, "Read crossed a block")
				self.offset += 1
				self.state = "read"
		else:
			check(self.state == "end" and not high, "Write data or unexpected clock", self.state)

	def output(self, command):
		prior = self.pins
		self.pins = pins = ((prior & ~(command >> 16)) | command) & (CLOCK | DATA)
		if prior == pins:
			return
		check(self.owner.get(GPIOB) >> 24 == 0x66, "Both lines must be open drain")
		if prior & CLOCK and pins & CLOCK:
			if pins & DATA:
				check(self.state == "end")
				self.state = "idle"
				self.stops += 1
			else:
				check(self.state in ("idle", "restart_high"))
				self.state = "block" if self.state == "idle" else "select"
				self.starts += 1
		elif not prior & CLOCK and pins & CLOCK:
			self.raise_clock(int(bool(pins & DATA)))
		elif prior & CLOCK and not pins & CLOCK:
			self.low = False

	def read(self):
		return self.pins & ~(DATA if self.low or self.busy else 0)


def settings_tests(native, raw, names):
	class Settings(native):
		def __init__(self):
			super().__init__(raw, names)
			self.bus = ReadOnlyBus(self)

		def write(self, u, access, addr, width, value, context):
			if addr == GPIOB+16 and value & 0xc000c0:
				self.bus.output(value)
			if addr == GPIOB:
				check((value >> 24) & 15 in (4, 6) and value >> 28 in (4, 6))
			super().write(u, access, addr, width, value, context)

		def read(self, u, access, addr, width, value, context):
			if addr == GPIOB+8:
				check(width == 4 and self.get(GPIOB) >> 24 == 0x66)
				self.put(addr, self.bus.read(), width)
				return
			super().read(u, access, addr, width, value, context)

	def inspect(configure=None):
		b = Settings().boot()
		bus = b.bus
		if configure:
			configure(bus)
		check(not bus.starts)
		rows = b.transact(b"SETTINGS?\n", budget=32000000)
		check(rows[0] == "EEPROM CHECKING" and rows[-1] == "ok", rows)
		check(bus.state == "idle" and b.get(GPIOB) >> 24 == 0x44)
		check(not b.erase and not b.program and not b.card.starts)
		check(b.stack_sample() < 4096)
		return bus, rows[1:-1]

	bus, result = inspect()
	check(result == ["EEPROM 16 CHECKSUM OK READ ONLY", "DRIVE 3 SENSOR T:1 B:1 PROBE HIGH:0",
		"DIR INVERT XYZE 0 0 0 1", "ENABLE ON XYZE 0 0 0 0", "HOME DIR XYZ 1 1 1", "DUAL XYZ 0 0 0",
		"STEPS/MM XYZE 80.000 80.000 80.000 367.000", "LENGTH XYZ 105.000 105.000 210.450",
		"HOME MM/S XYZ 30.000 30.000 30.000", "PROBE XYZ -0.250 0.125 18.375",
		"ROD 215.000 RADIUS 106.700 PRINTABLE 105.000 LIFT 5.000", "ANGLE XYZ 210.000 330.000 90.000",
		"RADIUS TRIM XYZ -0.010 0.000 0.010", "ROD TRIM XYZ 0.000 0.100 -0.200",
		"ENDSTOP STEPS XYZ -16 0 8"], result)
	expected = Counter(range(1100))
	for address, length in ((0x66c, 13), (0x6a0, 49), (0x78c, 9), (0x7a8, 1)):
		expected.update(list(range(address, address+length))*2)
	check(bus.starts == 26 and bus.stops == 13 and bus.addresses == expected)
	for nack in (1, 2, 3, 17):
		_, rows = inspect(lambda bus: setattr(bus, "nack", nack))
		check(rows == ["EEPROM READ ERROR"], rows)
	for field, value, status in (("busy", True, "BUS BUSY"), ("unstable", 0x670, "UNSTABLE")):
		_, rows = inspect(lambda bus: setattr(bus, field, value))
		check(rows == ["EEPROM "+status], rows)
	for addr, status in ((0, "NO MARKER"), (103, "CHECKSUM"), (105, "VERSION"), (881, "NUMBER")):
		def corrupt(bus):
			e = bus.bytes
			e[addr] ^= 1
			if addr == 881:
				pack_into("<I", e, addr, 0x7fc00000)
			if addr != 103:
				e[104] = (sum(e[:1100])-e[104]) & 255
		_, rows = inspect(corrupt)
		check(rows == ["EEPROM "+status], rows)
	print("PASS EEPROM read-only bus, 1244 bytes, 13 stops, address NACKs and 6 settings faults", flush=True)


def number_tests():
	# Feed the linked decoder exact binary32 patterns. Binary64 represents
	# all their finite products by 1000 exactly in this range.
	payload, syms = unpack_slot((OUT/"A.elf").read_bytes(), "A")
	cpu = Machine({SLOTS["A"]: bytes(PREFIX)+payload}, {})
	record, dest = SRAM+0x8000, SRAM+0xa000
	registers = [0x04abcd00+i for i in range(13)]
	e = image()
	count = 0
	for exponent in (*range(114, 144), 0, 1, 254, 255):
		for bits in (0, 1, 0x31237, 0x700000, 0x7fffff):
			for sign in (0, 1):
				raw = (sign << 31) | (exponent << 23) | bits
				pack_into("<I", e, 3, raw)
				e[104] = (sum(e[:1100])-e[104]) & 255
				cpu.cpu.mem_write(record, bytes(e))
				error, = cpu.run(syms["q5_decode_settings"], (record, dest), registers, 1, 50000, 1)
				if exponent > 141:
					check(error, "Non-finite or out-of-range value accepted", hex(raw))
				else:
					number, = unpack("<f", pack("<I", raw))
					want = math.floor(abs(number)*1000+0.5)*(-1 if sign else 1)
					check(not error and cpu.read(dest) == want & 0xffffffff, hex(raw), want, cpu.read(dest))
				count += 1
	print("PASS", count, "binary32 patterns in the linked fixed-point settings decoder", flush=True)
