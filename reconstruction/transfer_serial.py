"""Exercise serial constructors, baud selection, start, drain and stop against stock."""
from itertools import product
from random import Random
from struct import pack

import unicorn as uc

from machine import FLASH, REGS, require
from sd_card import BANK, reg
from transfer_buffer import PORT, USART, USED, frame, request

CONTROL, QUEUE, SETTINGS = 0x20004200, 0x20004300, 0x20004400
QUEUES, CONSOLE = 0x2000b95c, 0x2000ba5c
UARTS = (USART, 0x40004c00, 0x40004400, 0x40004800)
CLOCKS, METHOD_TABLE = 0x40021004, FLASH+0x72f20
BAUD = (0, 1, 9600, 57600, 115200, 250000, 921600, 1500000, 0x40000000, 0x80000000, 0xffffffff)


def clock_setup(pair, value=0x1d0408):
	pair.write(0x20002840, bytes([0, 0, 0, 0, 1, 2, 3, 4, 1, 2, 3, 4, 6, 7, 8, 9, 2, 4, 6, 8]))
	reg(pair, CLOCKS, value)


def port_value(m, address, size=2):
	return int.from_bytes(m.banks[BANK][address-BANK:address-BANK+size], "little")


def initialize(pair, rng):
	m = pair.original
	require(m.read(METHOD_TABLE+20) == FLASH+0x2cbdf)
	for _ in range(18):
		pair.write(QUEUES-4, rng.randbytes(312))
		pair.call("serial_init")
		require(not m.read(QUEUES, 208))
		for p, q, i, irq in ((PORT, QUEUES, 0, 37), (CONSOLE, QUEUES+104, 3, 39)):
			require(m.read(p) == METHOD_TABLE and m.read(p+4) == 0 and m.read(p+8) == 1000)
			require(m.read(p+16) == q and m.read(p+20) == UARTS[i])
			require(m.read(p+40, 1) == irq and m.read(p+44) == i)
	for address in (QUEUE, QUEUES, QUEUES+104):
		for _ in range(8):
			pair.write(address-4, rng.randbytes(112))
			require(pair.call("receive_queue_init", address, results=1) == address)
			require(not m.read(address, 104))


def configure(pair, rng):
	for uart, baud, oversample, clock in product(UARTS, BAUD, (0, 0x8000), (0, 8, 0x1d0408, 0x3f3ff8)):
		clock_setup(pair, clock)
		for offset in (8, 12, 16, 20):
			reg(pair, uart+offset, rng.getrandbits(32))
		fields = [rng.getrandbits(16) for _ in range(5)]
		pair.write(SETTINGS, pack("<I5H", baud, *fields))
		# Change the bit between the divisor and fractional part reads.
		pair.feed(uart+12, [rng.randrange(65536), oversample, oversample ^ 0x8000])
		pair.call("uart_configure", uart, SETTINGS)
		require(pair.original.events[-1][:3] == ("write", uart+8, 2))

	clock_setup(pair)
	for uart, baud, factor in product(UARTS, BAUD, (8, 16)):
		reg(pair, uart+12, 0x8000 if factor == 8 else 0)
		pair.write(SETTINGS, pack("<I5H", baud, 0, 0, 0, 12, 0))
		pair.call("uart_configure", uart, SETTINGS)
		frequency = 72000000 if uart == USART else 36000000
		divisor = (baud*(factor//4)) & 0xffffffff
		scaled = frequency*25//divisor if divisor else 0
		fraction = ((scaled % 100)*factor+50)//100
		expected = ((scaled//100 << 4) | (fraction % factor)) & 65535
		require(port_value(pair.original, uart+8) == expected)


def start_stop(pair, rng):
	def discard(cpu, pc, size, m):
		port = cpu.reg_read(REGS[0])
		q = m.read(port+16)
		m.events.append(("discard", port, m.read(q+96), m.read(q+100)))

	hooks = []
	try:
		for m, pc in zip(pair.machines, (FLASH+0x2cbde, pair.entries["q5_serial_discard"])):
			hooks.append((m, m.cpu.hook_add(uc.UC_HOOK_CODE, discard, m, pc, pc)))
		for i, enabled, irq, group in product((0, 1, 2, 3, 4, 0x101), (0, 1, 2), (0, 31, 32, 63, 64, 67), (0, 3, 7)):
			uart = UARTS[i & 3]
			pair.write(CONTROL, rng.randbytes(48))
			pair.write(QUEUE, rng.randbytes(104))
			clock_setup(pair)
			for offset in (8, 12, 16, 20):
				reg(pair, uart+offset, rng.getrandbits(32))
			for m in pair.machines:
				m.banks[0xe000e000][0xd0d] = group
			require(pair.call("serial_construct", CONTROL, uart, irq, i, QUEUE, results=1) == CONTROL)
			baud = rng.choice(BAUD)
			pair.call("serial_start", CONTROL, baud, enabled)
			m = pair.original
			require(m.cpu.mem_read(CONTROL+24, 14) == pack("<I5H", baud, 0, 0, 0, 12, 0))
			require(port_value(m, uart+12) & 0x2000)
			irq_event = ("write", 0xe000e100 + (irq//32)*4, 4, 1 << (irq & 31))
			require(m.events.count(irq_event) == (2 if enabled else 0))
			tail = rng.randrange(96)
			pair.write(QUEUE+96, (tail+1) % 96)
			pair.write(QUEUE+100, tail)
			if not i:
				n = rng.randrange(5)
				pair.feed(USART, [0x20]*n+[0x80])
				if n:
					pair.feed(USART+4, range(n))
			pair.call("serial_stop", CONTROL)
			require(not port_value(m, uart+12) & 0x2000)
			require(("discard", CONTROL, tail, tail) in m.events)
			require(m.read(QUEUE+96) == m.read(QUEUE+100) == tail)
	finally:
		for m, hook in hooks:
			m.cpu.hook_del(hook)


def sessions(pair):
	for clock, baud in product((0, 0x1d0408), (9600, 115200, 250000)):
		pair.call("serial_init")
		clock_setup(pair, clock)
		pair.call("serial_start", CONSOLE, baud, 1)
		pair.call("serial_start", PORT, 115200, 1)
		reg(pair, USART, 0x80)
		pair.write(USED, 0)
		request(pair, 2, b"o", b"")
		request(pair, 2, b"k\n", frame(2, b"ok\n"))
		pair.call("serial_stop", PORT)
		require(port_value(pair.original, UARTS[3]+12) & 0x2000)
		pair.call("serial_stop", CONSOLE)
		require(not port_value(pair.original, UARTS[3]+12) & 0x2000)


def verify(pair):
	rng = Random(0x2ca06)
	pair.reset(rng.randbytes(65536))
	initialize(pair, rng)
	configure(pair, rng)
	start_stop(pair, rng)
	sessions(pair)
