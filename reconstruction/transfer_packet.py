"""Exercise the stock serial packet exchange with a synthetic receive queue."""
from contextlib import contextmanager
from itertools import product
from random import Random
from struct import pack

import unicorn as uc

from machine import FLASH, require
from transfer_buffer import INPUT, sent, serial_ready

RX, TAIL, HEAD = 0x2000a644, 0x2000aa44, 0x2000aa48
VALUE, LENGTH, TICKS = 0x20004200, 0x20004204, 0x2000ce74


def packet(command, body=b"", value=0, direction=1):
	content = pack("<BBHI", direction, command & 255, len(body), value)+body
	if direction or (command & 255) != 8:
		content = content.replace(b"\xdb", b"\xdb\xdd").replace(b"\xc0", b"\xdb\xdc")
	return b"\xc0"+content+b"\xc0"


def enqueue(m, data):
	head = m.read(HEAD)
	require(len(data) <= (m.read(TAIL)-head-1) & 1023)
	first = min(1024-head, len(data))
	if first:
		m.write(RX+head, data[:first])
	if first < len(data):
		m.write(RX, data[first:])
	m.write(HEAD, (head+len(data)) & 1023)


def queue(pair, data=b"", start=0):
	pair.write(TAIL, start)
	pair.write(HEAD, start)
	for m in pair.machines:
		enqueue(m, data)


@contextmanager
def clock(pair, update):
	# Supply a deterministic time and any newly arrived bytes immediately
	# before the real counter load. Each machine has a separate queue.
	indices = {m: 0 for m in pair.machines}

	def tick(cpu, pc, size, m):
		i = indices[m]
		indices[m] += 1
		value = update(m, i) & 0xffffffff
		m.write(TICKS, value)
		m.events.append(("time", TICKS, 4, value))

	hooks = []
	try:
		for m, pc in zip(pair.machines, (FLASH+0x2a4e6, pair.entries["q5_millis"])):
			hooks.append((m, m.cpu.hook_add(uc.UC_HOOK_CODE, tick, m, pc, pc)))
		yield
	finally:
		for m, hook in hooks:
			m.cpu.hook_del(hook)


def transmit(pair, rng):
	for command, length in product((0, 2, 3, 8, 0xc0, 0xdb, 0x108), (0, 1, 2, 3, 4, 8, 17, 36, 192, 219, 255, 256, 1040)):
		body = (b"\xc0\xdb\xc0\xdb\xdb\xc0\xdb\xc0"+rng.randbytes(length))[:length]
		value = rng.choice((0xc0c0c0c0, 0xdbdbdbdb, 0x42dbc0aa, rng.getrandbits(32)))
		stale = rng.randbytes(rng.randrange(16))
		queue(pair, stale, 1020)
		if body:
			pair.write(INPUT, body)
		pair.call("transfer_send", command, value, INPUT if body else 0, length, limit=500000)
		m = pair.original
		require(sent(m) == packet(command, body, value, 0))
		require(m.read(TAIL) == m.read(HEAD) and m.events.count(("write", 0x40003000, 4, 0xaaaa)) == len(stale))
	for body in (b"A", b"ABC", b"\xdb\xc0"*512, bytes(range(256))*4):
		queue(pair)
		pair.write(INPUT, body)
		pair.call("transfer_send", 3, 0, INPUT, len(body), limit=500000)
		require(sent(pair.original) == packet(3, body, 0, 0))


def receive(pair, rng):
	# The body is consumed even when the command or direction is wrong.
	for command, length, has_value, split in product((0, 1, 8, 0xc0, 0xdb, 0x108), (0, 1, 2, 3, 15, 64, 192, 219, 319),
			(False, True), (False, True)):
		value = rng.choice((0xc0dbdb00, 0xdbdbc0c0, rng.getrandbits(32)))
		body = (b"\xc0\xdb"+rng.randbytes(length))[:length]
		data = packet(command, body, value)
		queue(pair, start=rng.randrange(1024))
		pair.write(VALUE, 0xabababab)
		pair.write(LENGTH, 0xffffffff)

		def arrive(m, i):
			if split:
				enqueue(m, (data+b"!")[i*2:i*2+2])
			elif not i:
				enqueue(m, data+b"!")
			return 0xfffffff8+i

		with clock(pair, arrive):
			result = pair.call("transfer_reply", command, VALUE if has_value else 0, LENGTH, len(data)+5, results=1)
		m = pair.original
		require(result == 0 and m.read(LENGTH) == length and m.read(VALUE) == (value if has_value else 0xabababab))
		if not split:
			require((m.read(HEAD)-m.read(TAIL)) & 1023 == 1)


def errors(pair):
	ok = packet(2, b"ab", 0x1234)
	for data, result in ((b"", 1), (b"?", 7), (b"\xc0", 1), (b"\xc0\x01", 1), (b"\xc0\xc0\0", 7),
			(b"\xc0\xdb\0", 7), (ok[:-1], 1), (ok[:-1]+b"!", 7), (ok[:9]+b"\xdb\x01!", 7),
			(ok[:9]+b"\xc0!", 7), (packet(2, b"", 3, 0), 6), (packet(3, b"abc"), 6)):
		queue(pair, data)
		with clock(pair, lambda m, i: 0xfffffffa+i):
			require(pair.call("transfer_reply", 2, VALUE, LENGTH, 16, results=1) == result)
	for timeout in (0, 1, 4, 9, 10, 11, 12, 13):
		queue(pair, ok)
		with clock(pair, lambda m, i: 0xfffffff9+i):
			ret = pair.call("transfer_reply", 2, VALUE, LENGTH, timeout, results=1)
			require(ret == (1 if timeout < 12 else 0))
			require(pair.original.read(LENGTH) == (2 if timeout >= 9 else 0))

	# Exercise the stock rereads by removing queued input between two polls.
	for drop, start in product((3, 4), (False, True)):
		queue(pair)
		reads = {m: 0 for m in pair.machines}

		def incoming(m, i):
			if i == 0:
				enqueue(m, b"\xc0\xdb\xdc\x01")
			return i

		def available(m, *_):
			reads[m] += 1
			if reads[m] == drop+start:
				m.write(TAIL, m.read(HEAD))
			return (m.read(HEAD)-m.read(TAIL)) & 1023

		with pair.intercept("usart1_available"), clock(pair, incoming):
			pair.mock("usart1_available", available)
			if start:
				require(pair.call("transfer_begin", 0, 0, results=1) == 9)
			else:
				require(pair.call("transfer_reply", 2, 0, LENGTH, 12, results=1) == 9)


def begin(pair):
	for offset, size, result in product((0, 1023, 1024, 0xdb00c055), (0, 1, 1023, 1024, 1025, 0xdbdb00c0, 0xc0c0dbdb, 0xffffffff),
			(0, 1, 3, 6, 7)):
		timeout = 15000 if size else 500
		queue(pair, b"old", 1018)
		data = {0: packet(2, b"\xc0\xdb"), 1: b"", 3: packet(2), 6: packet(1, b"\x01"), 7: b"bad"}[result]

		def answer(m, i):
			if i == 1:
				enqueue(m, data)
			return 0xfffffffe+(0 if not i else timeout if i <= 16 else timeout+1)

		with clock(pair, answer):
			require(pair.call("transfer_begin", offset, size, results=1) == result)
		body = pack("<IIII", size, ((size+1023) & 0xffffffff)//1024, 1024, offset & ~1023)
		require(sent(pair.original) == packet(2, body, 0, 0))


def verify(pair):
	rng = Random(0x4daac)
	pair.reset(rng.randbytes(65536))
	serial_ready(pair)
	transmit(pair, rng)
	receive(pair, rng)
	errors(pair)
	begin(pair)


def verify_limits(pair):
	"""Receive a full 16-bit body over repeated wraps of the 1 KiB queue."""
	pair.reset()
	queue(pair, start=1023)
	body = (bytes(range(256))*256)[:-1]
	stream = packet(3, body, 0xdbc0dbc0)
	positions = {m: 0 for m in pair.machines}

	def arrive(m, i):
		if i % 256 == 0:
			start = positions[m]
			free = (m.read(TAIL)-m.read(HEAD)-1) & 1023
			data = stream[start:start+free]
			enqueue(m, data)
			positions[m] += len(data)
		return i

	with clock(pair, arrive):
		require(pair.call("transfer_reply", 3, VALUE, LENGTH, 66000, results=1, limit=18000000) == 0)
		require(pair.original.read(LENGTH) == 65535 and pair.original.read(VALUE) == 0xdbc0dbc0)
		require(pair.original.read(HEAD) == pair.original.read(TAIL))
