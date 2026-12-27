"""Check SPI2 and DMA register traffic, including the serial flash command."""
from itertools import product
from random import Random
from struct import pack

from machine import require

DMA = 0x40020000
RX, TX = DMA+0x44, DMA+0x58
SPI = 0x40003800
STATUS, DATA = SPI+8, SPI+12
ERROR, MODE = 0x20002884, 0x20002888
BUFFER = 0x20004001


def registers(pair, rng):
	config = 0x20000400
	for spi in (0x40013000, SPI, 0x40003c00):
		for initial, mask in product((0, 0x4501, 0xffff), (0, 1, 2, 0xf0, 0x8001)):
			pair.write(config, rng.randbytes(18))
			pair.write(spi, initial, 2)
			pair.write(spi+28, initial, 2)
			pair.call("spi_configure", spi, config)
			for on in (0, 1):
				pair.call("spi_enable", spi, on)
				pair.call("spi_dma_request", spi, mask, on)
			pair.call("spi_send", spi, initial)
			pair.feed(spi+12, [initial])
			require(pair.call("spi_receive", spi, results=1) == initial)
			pair.feed(spi+8, [initial])
			require(pair.call("spi_flag", spi, mask, results=1) == bool(initial & mask))
	for controller, channels in ((DMA, 7), (DMA+0x400, 5)):
		for i, initial in product(range(channels), (0, 0x8035, 0xffffffff)):
			channel = controller + 8 + 20*i
			pair.write(channel, initial)
			pair.write(controller+4, 0)
			pair.call("dma_reset", channel)
			require(pair.original.events[-1] == ("write", controller+4, 4, 15 << (4*i)))
			pair.write(config, rng.randbytes(44))
			pair.write(channel, initial)
			pair.call("dma_configure", channel, config)
			for on in (1, 0):
				pair.call("dma_enable", channel, on)
				pair.call("dma_interrupts", channel, 14, on)
			mask = 2 << (4*i)
			pair.feed(controller, [initial])
			result = pair.call("dma_flag", mask | ((controller != DMA) << 28), results=1)
			require(result == bool(initial & (mask | ((controller != DMA) << 28))))


def modes(pair):
	for old, mode in product((0, 1), repeat=2):
		pair.write(MODE, old)
		pair.call("spi_dma_mode", mode)
		require(pair.original.read(MODE) == mode)
		require(bool(pair.original.events) == (old != mode))


def reads(pair, rng):
	for mode, count, pending in product((0, 1), (0, 1, 4, 31, 32, 33, 99, 512), (0, 1)):
		use_dma = mode and count > 32
		pair.write(MODE, mode)
		pair.write(ERROR, 0, 1)
		pair.write(BUFFER, bytes([0xcd])*512)
		address = rng.getrandbits(32)
		payload = rng.randbytes(count)
		# Each transmitted byte consumes an RX word. Include a busy poll
		# before TXE and RXNE. The four response bytes for the header are ignored.
		status = [0, 2, 0, 1] * (4 if use_dma else 4+count)
		if use_dma:
			pair.feed(STATUS, status + [0, 0, 2])
			pair.feed(DATA, [30, 40, 50, 60, 70])
			pair.feed(DMA, [0, 1, 1 << 13])
			pair.feed(RX+4, [pending])
		else:
			pair.feed(STATUS, status)
			pair.feed(DATA, [30, 40, 50, 60, *payload])
		pair.call("spi_read", BUFFER, address, count, limit=500000)
		events = pair.original.events
		require(events[0] == ("write", 0x40010c14, 4, 4096))
		require(events[-1] == ("write", 0x40010c10, 4, 4096))
		tx = bytes(e[3] for e in events if e[:2] == ("write", DATA))
		header = bytes([3]) + address.to_bytes(4, "big")[1:]
		if use_dma:
			require(tx == header and ("write", RX+12, 4, BUFFER) in events)
			require(("write", TX+12, 4, 0x2000288c) in events)
			require(pair.original.read(ERROR, 1) == pending)
		else:
			require(tx == header + bytes([0xa5])*count)
			require(pair.original.cpu.mem_read(BUFFER, count) == payload)


def exchange(pair):
	# Both waits permit success on poll 501. No transfer follows a TX timeout.
	for tx, rx in product((0, 1, 500, 501), repeat=2):
		if tx == 501 and rx:
			continue
		status = [1]*tx
		sent, received = tx < 501, tx < 501 and rx < 501
		if sent:
			status += [2] + [2]*rx
		if received:
			status.append(1)
			pair.feed(DATA, [0x9ca5])
		pair.feed(STATUS, status)
		result = pair.call("spi2_exchange", 0x6d, results=1)
		require(result == (0xa5 if received else 0))
		traffic = [event for event in pair.original.events if event[1] == DATA]
		expected = [("write", DATA, 2, 0x6d)] if sent else []
		if received:
			expected.append(("read", DATA, 2, 0x9ca5))
		require(traffic == expected, tx, rx)


def timeout(pair):
	# Exhaust both busy loops, with one byte still outstanding.
	pair.write(MODE, 1)
	pair.write(ERROR, 0, 1)
	pair.feed(STATUS, [3]*8 + [0]*200001)
	pair.feed(DATA, [0]*5)
	pair.feed(DMA, [0]*200001)
	pair.feed(RX+4, [1])
	pair.call("spi_read", BUFFER, 0x601000, 33, limit=5000000)
	require(pair.original.read(ERROR, 1) == 1)


def characters(pair):
	# Run the real conversion and the SPI flash reader together. Simulate
	# the eight byte exchanges for a record in the middle of each table.
	pair.write(0x2000a640, 56)
	for direction, code, result in ((0, 0x4e2d, 0x8140), (1, 0x8140, 0x4e2d)):
		pair.feed(STATUS, [3]*16)
		pair.feed(DATA, [0]*4 + list(pack("<HH", code, result)))
		require(pair.call("fat_convert", code, direction, results=1) == result)
		tx = bytes(e[3] for e in pair.original.events if e[:2] == ("write", DATA))
		require(tx == bytes([3, 0x60, 0x10, 12 + 28*direction]) + bytes([0xa5])*4)


def verify(pair):
	rng = Random(0x2483c)
	pair.reset(rng.randbytes(65536))
	registers(pair, rng)
	exchange(pair)
	modes(pair)
	reads(pair, rng)
	timeout(pair)
	characters(pair)
