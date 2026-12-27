"""Check SPI2 setup and page programming on the simulated peripheral bus."""
from itertools import product
from random import Random

from machine import require
from sd_card import reg
from transfer import DMA, RX, TX, SPI, STATUS, DATA, MODE, BUFFER
from transfer_serial import port_value

GPIO_A, GPIO_B = 0x40010800, 0x40010c00
SELECT, RELEASE = GPIO_B+20, GPIO_B+16


def startup(pair, rng):
	pair.reset()
	m = pair.original
	for mode, delay in product((0, 1, 2, 0xffffffff), (0, 1, 4, 501)):
		for port in (GPIO_A, GPIO_B+4, 0x40021014, 0x40021018, 0x4002101c,
				SPI, SPI+4, SPI+16, DMA+4, RX, TX):
			reg(pair, port, rng.getrandbits(32))
		pair.write(MODE, mode)
		pair.feed(STATUS, [1]*delay+[2]+[2]*delay+[1])
		pair.feed(DATA, [rng.randrange(65536)])
		pair.call("spi_init")
		require([e for e in m.events if e[0] == "write" and e[1] == DATA] == [("write", DATA, 2, 0xab)])
		require(m.read(MODE) == mode and port_value(m, SPI+4) & 3 == 3)
		require(port_value(m, SPI) & 0x7ff == 0x34f)
		for channel, flags, memory in ((RX, 0x2080, 0x200028b8), (TX, 0x1010, 0x2000288c)):
			require(tuple(port_value(m, channel+i, 4) for i in range(0, 16, 4)) == (flags, 16384, DATA, memory))


def transactions(m):
	frames = []
	pending = None
	for op, address, width, value in m.events:
		if op != "write":
			continue
		if address == SELECT:
			require(pending is None and (width, value) == (4, 4096))
			pending = bytearray()
		elif address == DATA:
			require(pending is not None and width == 2)
			pending.append(value)
		elif address == RELEASE:
			require(pending is not None and (width, value) == (4, 4096))
			frames.append(bytes(pending))
			pending = None
		else:
			raise AssertionError((address, width, value))
	require(pending is None)
	return frames


def program(pair, address, payload, delayed=False, busy=0):
	# Derive expected pages from absolute boundaries, including the empty
	# program command for aligned exact multiples and zero-length writes.
	edges = [0, *range(256-(address & 255), len(payload), 256), len(payload)]
	if payload and address % 256 == len(payload) % 256 == 0:
		edges.append(len(payload))
	expected, replies = [], []
	for start, stop in zip(edges, edges[1:]):
		target = (address+start) & 0xffffff
		frame = b"\x02"+target.to_bytes(3, "big")+payload[start:stop]
		expected.extend([b"\x06", frame, b"\x05"+b"\xa5"*(1+busy)])
		replies.extend([0xffff]*(len(frame)+2)+[0x101]*busy+[0xfffe])
	if payload:
		pair.write(BUFFER, payload)
	pair.feed(DATA, replies)
	pair.feed(STATUS, ([1, 2, 2, 1] if delayed else [3, 3])*len(replies))
	pair.call("spi_write", BUFFER if payload else 0, address, len(payload), limit=2500000)
	require(transactions(pair.original) == expected, hex(address), len(payload))
	require(pair.original.cpu.mem_read(BUFFER, len(payload)) == payload)


def round_trip(pair, rng):
	# Rebuild the simulated flash bytes from bus traffic. Return those
	# bytes through the real polled read path, including a 24-bit wrap.
	pair.write(MODE, 0)
	stored = {}
	for address, count in ((4, 7), (0x854, 41), (0x920, 65), (0x920, 8), (0xfffff8, 39), (0x8abc0100, 512)):
		payload = rng.randbytes(count)
		program(pair, address, payload, busy=2)
		for frame in transactions(pair.original)[1::3]:
			start = int.from_bytes(frame[1:4], "big")
			for i, value in enumerate(frame[4:]):
				stored[(start+i) & 0xffffff] = value
		data = bytes(stored[(address+i) & 0xffffff] for i in range(count))
		pair.write(BUFFER, bytes(count))
		pair.feed(STATUS, [3, 3]*(4+count))
		pair.feed(DATA, [0]*4+list(data))
		pair.call("spi_read", BUFFER, address, count)
		require(pair.original.cpu.mem_read(BUFFER, count) == payload)


def verify(pair):
	rng = Random(0x23e28)
	startup(pair, rng)
	for offset, delayed in product((0, 1, 4, 32, 127, 128, 254, 255), (False, True)):
		address = (rng.getrandbits(24) << 8) | offset
		first = 256-offset
		for n in sorted({0, 1, 2, first-1, first, first+1, 255, 256, 257, 256+first, 512, 768+first+1}):
			program(pair, address, rng.randbytes(n), delayed, 3 if delayed else 0)
	round_trip(pair, rng)
