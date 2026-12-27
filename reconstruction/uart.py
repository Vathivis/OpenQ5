"""Check both serial queues, error sequences, delayed TX and receive interrupts."""
from itertools import product
from random import Random
from struct import pack

from machine import require

CONSOLE, QUEUE, BLOCK = 0x2000ba5c, 0x20000200, 0x2000a644
USART1, USART3 = 0x40013800, 0x40004800


def configure(pair):
	pair.write(CONSOLE+16, pack("<II", QUEUE, USART3))
	pair.write(USART3, 0x80, 2)


def verify(pair):
	rng = Random(0x2cc00)
	pair.reset(rng.randbytes(65536))
	configure(pair)
	for uart in (USART1, USART3):
		for raw in (0, 0x41, 0xff, 0x100, 0x1ff, 0x8001, 0xffff):
			pair.call("uart_write", uart, raw)
			pair.write(uart+4, raw, 2)
			require(pair.call("uart_read", uart, results=1) == raw & 511)
			for mask in (0, 1, 8, 0x20, 0x80, 0xffff):
				pair.write(uart, raw, 2)
				pair.call("uart_flag", uart, mask, results=1)
				pair.call("uart_clear", uart, mask)
		for enabled in (0, 1):
			pair.write(uart+12, rng.getrandbits(32))
			pair.call("uart_enable", uart, enabled)
			for mask in (0x40, 0x80, 0xc0):
				pair.call("uart_dma_enable", uart, mask, enabled)
			for source in (0x525, 0x727, 0x424, 0x846, 0x60, 0x362, 0x66, 0xffff):
				pair.call("uart_interrupt_enable", uart, source, enabled)
				for status in (0, 0x20, 0xff, 0xffff):
					pair.write(uart, status, 2)
					pair.call("uart_pending", uart, source, results=1)
				pair.call("uart_clear_pending", uart, source)
	for wait in (0, 1, 3, 49):
		pair.feed(USART3, [0x40]*wait + [0x80])
		require(pair.call("serial_byte", CONSOLE, 0x90, results=1) == 1)
		pair.feed(USART1, [0x20]*wait + [0])
		pair.call("usart1_flush")
	for head, tail in product((0, 1, 45, 94, 95), repeat=2):
		pair.write(QUEUE+96, pack("<II", head, tail))
		for byte in (0, 65, 255):
			pair.call("enqueue_text", QUEUE, byte)
		pair.call("serial_available", CONSOLE, results=1)
		pair.call("serial_read", CONSOLE, results=1)
		pair.call("serial_discard", CONSOLE)
		require(pair.call("serial_read", CONSOLE, results=1) == 0xffffffff)
	for head, tail in ((0, 0), (1, 0), (0, 1), (1023, 1022), (3, 1020), (987, 77)):
		for limit in (0, 1, 4, 1023, 2048):
			pair.write(BLOCK+1024, pack("<II", tail, head))
			count = pair.call("usart1_available", results=1)
			require(count == (head-tail) % 1024)
			require(pair.call("usart1_read", 0x20001000, limit, results=1) == min(count, limit))
	pair.call("usart1_reset")
	require(pair.original.read(BLOCK, 1032) == 0)
	for name in ("serial_receive", "usart3_irq", "usart1_receive", "usart1_irq"):
		uart = USART1 if name.startswith("usart1") else USART3
		args = [CONSOLE] if name == "serial_receive" else []
		for errors, enabled, pending, full in product((0, 1, 2, 8, 11), (0, 32), (0, 32), (False, True)):
			# An occupied final slot drops the next byte. An empty queue
			# at the same head wraps the write position back to zero.
			pair.write(QUEUE+96, pack("<II", 95, 0 if full else 95))
			pair.write(BLOCK+1024, pack("<II", 0 if full else 1023, 1023))
			pair.write(uart+12, enabled, 2)
			pair.write(uart+4, 0x1ae, 2)
			pair.feed(uart, (errors & 1, errors & 8, errors & 2, pending))
			pair.call(name, *args)
			address, capacity = (BLOCK, 1024) if uart == USART1 else (QUEUE, 96)
			head = pair.original.read(address + (1028 if uart == USART1 else 96))
			accepted = pending and enabled and not full
			require(head == (0 if accepted else capacity-1))
			if accepted:
				require(pair.original.read(address+capacity-1, 1) == 0xae)
