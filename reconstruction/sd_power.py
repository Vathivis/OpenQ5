"""Send synthetic responses through the stock and rewritten SDIO interfaces."""
from contextlib import contextmanager
from itertools import product
from struct import Struct

from machine import require
from sd_card import TYPE, CLOCK, POWER, ARG, CMD, INDEX, STATUS, CLEAR, RESP, reg

SENT, OK, CRC, TIMEOUT = 128, 64, 1, 4
READY, HIGH = 0x80000000, 0x40000000
LAST = [0]*9999


def setup(pair):
	pair.write(TYPE, 99, 1)
	for address, value in ((CMD, 0x5a5a07ff), (CLOCK, 0xabcdef01), (POWER, 0x12345678),
			(CLEAR, 0xff00), (INDEX, 55), (RESP, 0)):
		reg(pair, address, value)


def power(pair, flags, *, indices=(), replies=(), limit=1000000):
	setup(pair)
	pair.feed(STATUS, flags)
	if indices:
		pair.feed(INDEX, indices)
	if replies:
		pair.feed(RESP, replies)
	return pair.call("sd_power_on", results=1, limit=limit)


def commands(pair):
	writes = [(address, value) for op, address, width, value in pair.original.events if op == "write"]
	arguments = [value for address, value in writes if address == ARG]
	commands = [value & 63 for address, value in writes if address == CMD][4::5]
	require(len(arguments) == len(commands))
	return list(zip(commands, arguments))


def sd_cards(pair):
	for echo, ocr, busy, delay in product((OK, CRC, TIMEOUT, OK | TIMEOUT), (READY, READY | HIGH),
			(0, 1, 3), (0, 2)):
		legacy = bool(echo & TIMEOUT)
		flags = [SENT, echo]+[SENT]*legacy+[OK]+[OK, OK]*(busy+1)
		flags = [v for flag in flags for v in [0]*delay+[flag]]
		response = [0]+[0, 0]*busy+[0, ocr]
		require(power(pair, flags, replies=response) == 0)
		require(pair.original.read(TYPE, 1) == (2 if ocr & HIGH else int(not legacy)))
		req = 0x91100000 if legacy else 0xd1100000
		expected = [(0, 0), (8, 0x1aa)]+[(0, 0)]*legacy+[(55, 0)]+[(55, 0), (41, req)]*(busy+1)
		require(commands(pair) == expected)
		require(("write", POWER, 4, 3) in pair.original.events)
		require(("write", CLOCK, 4, 0x166) in pair.original.events)

	for flags, index, reply, code in (([TIMEOUT], [], [], 3), ([TIMEOUT | CRC], [], [], 3),
			([CRC], [], [], 1), ([OK], [0], [], 16), ([OK], [55], [8], 8),
			([OK, TIMEOUT], [55], [0], 3), ([OK, CRC], [55], [0, READY], 0)):
		require(power(pair, [SENT, OK, OK]+flags, indices=[55]+index, replies=[0]+reply) == code)
		require(pair.original.read(TYPE, 1) == 1)


def mmc_cards(pair):
	for failure, busy, ocr in product(("timeout", "crc", "index", "error"), (0, 1, 3),
			(READY, READY | HIGH, 0xa0000000, 0xe0000000)):
		initial = {"timeout": TIMEOUT, "crc": CRC}.get(failure, OK)
		index = [54] if failure == "index" else [55] if failure == "error" else []
		flags = [SENT, OK, initial, SENT, SENT]+[CRC]*busy+[OK]
		response = ([8] if failure == "error" else [])+[0]*busy+[ocr]
		require(power(pair, flags, indices=index, replies=response) == 0)
		require(pair.original.read(TYPE, 1) == (7 if ocr == READY | HIGH else 3))
		require(commands(pair) == [(0, 0), (8, 0x1aa), (55, 0), (0, 0xf0f0f0f0), (0, 0)]+[(1, 0xc0ff8000)]*(busy+1))
	for echo in (TIMEOUT, OK):
		flags = [SENT, echo]+[SENT]*(echo == TIMEOUT)+[TIMEOUT, SENT, SENT, TIMEOUT]
		require(power(pair, flags) == 3)
		require(pair.original.read(TYPE, 1) == (99 if echo == TIMEOUT else 1))


def polls(pair):
	for last in (0, SENT):
		start = LAST+[last]+([SENT] if last else [])
		require(power(pair, start+[OK, OK, OK, OK], replies=[0, 0, READY | HIGH]) == 0)
		require(len(commands(pair)) == (6 if last else 5))
	for last in (0, OK, CRC, TIMEOUT):
		flags = [SENT]+LAST+[last]+([SENT] if last else [])+[OK, OK, OK]
		require(power(pair, flags, replies=[0, 0, READY]) == 0)
		require(pair.original.read(TYPE, 1) == int(not last))
	for start in ([SENT, TIMEOUT], [SENT, OK, CRC], [SENT, OK, CRC, SENT]):
		require(power(pair, start+LAST+[SENT]) == 3)
	for repeats in (1, 2):
		require(power(pair, [SENT, OK, TIMEOUT]+[0]*10000*repeats+[SENT]*(2-repeats)+[OK],
			replies=[READY]) == 0)


class PortTrace(bytearray):
	"""Lossless fixed-width records for millions of register operations."""
	record = Struct("<BBII")

	def append(self, event):
		op, address, width, value = event
		require(op in ("read", "write"))
		self.extend(self.record.pack(op == "write", width, address, value))


@contextmanager
def packed_ports(pair):
	previous = [m.events for m in pair.machines]
	try:
		for m in pair.machines:
			m.events = PortTrace()
		yield
	finally:
		for m, events in zip(pair.machines, previous):
			m.events = events


def verify_limits(pair):
	# A finite input stream makes any extra status read fail immediately.
	# count=0 avoids Unicorn's instruction hook during the long settle loops.
	pair.reset()
	with packed_ports(pair):
		require(power(pair, (LAST+[SENT])*74, limit=0) == 3)
		n = 65535
		flags = [SENT, OK, OK]+[OK, OK]*n
		require(power(pair, flags, replies=[0]+[0, 0]*(n-1)+[0, READY], limit=0) == 27)
		require(pair.original.read(TYPE, 1) == 1)
		prefix = [SENT, OK, TIMEOUT, SENT, SENT]
		for extra, code in ((1, 0), (n, 27)):
			flags = prefix+[OK]*(n+extra)
			require(power(pair, flags, replies=[0]*(n+extra-1)+[READY | HIGH], limit=0) == code)
			require(pair.original.read(TYPE, 1) == (7 if extra == 1 else 1))


def verify(pair):
	pair.reset()
	sd_cards(pair)
	mmc_cards(pair)
	polls(pair)
