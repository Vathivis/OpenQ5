"""Compare each SD to serial transfer state with synthetic data and a simulated peer."""
from functools import reduce
from itertools import product
from operator import xor
from random import Random
from struct import pack

from machine import SP, require
from sd_blocks import BLOCK_SERVICES, VOLUME, LOCKS, header
from sd_files import descriptor, fragmented
from sd_open import prepare
from transfer_buffer import USART, serial_ready
from transfer_packet import HEAD, TAIL, clock, enqueue, packet, queue
from transfer_serial import clock_setup

JOB = 0x2000b158
SIZE, OFFSET, PHASE, LIMIT, ATTEMPTS, LAST, STARTED, NUMBER, PROGRESS, ERROR = (JOB+i for i in
	(0x228, 0x22c, 0x230, 0x234, 0x238, 0x23c, 0x240, 0x244, 0x248, 0x24c))
WATCHDOG = ("write", 0x40003000, 4, 0xaaaa)
SYNC = packet(8, b"\x07\x07\x12\x20"+b"\x55"*32, direction=0)


def ack(command):
	return packet(command, b"\0\0")


def data_frame(index, payload):
	body = payload.ljust(1024, b"\xff")
	return packet(3, pack("<IIII", 1024, index, 0, 0)+body, reduce(xor, body, 0xef), 0)


def begin_frame(offset, size):
	sectors = ((size+4095) & 0xffffffff) >> 12
	first = min(sectors, 16-(offset >> 12 & 15))
	count = (sectors+1)//2 if sectors < first*2 else sectors-first
	return packet(2, pack("<IIII", count*4096, count*4, 1024, offset & ~1023), direction=0)


def wire(m):
	return bytes(e[3] for e in m.events if e[:3] == ("write", USART+4, 2))


class Peer:
	"""Deliver a response only after a complete frame reaches the USART."""
	def __init__(self, pair, answers, start=1000, increment=1):
		self.answers = answers
		self.increment = increment
		self.time = {m: start for m in pair.machines}
		self.cursor = {m: 0 for m in pair.machines}
		self.ends = {m: 0 for m in pair.machines}

	def tick(self, m, i):
		for event in m.events[self.cursor[m]:]:
			if event == ("write", USART+4, 2, 0xc0):
				self.ends[m] += 1
				if not self.ends[m] % 2:
					index = self.ends[m]//2-1
					require(index < len(self.answers), "Unexpected packet", index)
					enqueue(m, self.answers[index])
		self.cursor[m] = len(m.events)
		result = self.time[m]
		# Advance time beyond any receive deadline when the peer is silent.
		if m.events and m.events[-1] == WATCHDOG and m.read(HEAD) == m.read(TAIL):
			result += 20000
		self.time[m] = result + self.increment
		return result


def step(pair, phase, after, *, replies=(), expected=b"", now=1000, increment=1):
	pair.write(PHASE, phase, 1)
	peer = Peer(pair, replies, now, increment)
	with clock(pair, peer.tick):
		pair.call("wifi_update_step", limit=2200000)
	m = pair.original
	require(m.read(PHASE, 1) == after, phase, m.read(PHASE, 1), after)
	require(wire(m) == expected and peer.ends[m] == 2*len(replies))


def connections(pair):
	for phase in (0, 6, 7, 127, 128, 255):
		step(pair, phase, phase)
	for limit, attempts, ready in product((0, 1, 9), (0, 1, 3, 4, 36, 37), (0, 19, 20, 45)):
		pair.write(LIMIT, limit)
		pair.write(ATTEMPTS, attempts)
		pair.write(ERROR, 0xa5, 1)
		queue(pair, b"t"*ready, 1018)
		after = 5 if attempts == limit*4 or ready < 20 else 2
		step(pair, 1, after)
		m = pair.original
		require(m.read(ERROR, 1) == (2 if attempts == limit*4 else 0xa5))
		if after == 2:
			require(m.read(LAST) == m.read(STARTED) == 1000)


def sync(pair):
	queue(pair)
	for last, started in ((49, 500), (10, 0), (50, 498), (50, 499), (51, 499)):
		pair.write(LAST, (4-last) & 0xffffffff)
		pair.write(STARTED, (4-started) & 0xffffffff)
		pair.write(ATTEMPTS, 0)
		if last >= 50 and started+1 >= 500:
			step(pair, 2, 3, replies=[ack(8)], expected=SYNC, now=4)
		else:
			step(pair, 2, 2, now=4)

	wrong = ack(3)
	for attempts, reply in product((0, 1, 2, 5, 0xffffffff), (b"", b"?", b"\xc0\xc0\0", b"\xc0\xdb!\0",
			packet(8), packet(8, b"ABC"), wrong*11, wrong+b"?", wrong+packet(8), wrong*10+ack(8),
			ack(8), ack(8)*3, ack(8)+packet(8), packet(8, b"\xc0\xdb", 0xdbdbdbc0))):
		queue(pair, start=1020)
		pair.write(LAST, 0)
		pair.write(STARTED, 0)
		pair.write(ATTEMPTS, attempts)
		success = reply.startswith(ack(8)) or reply in (wrong+packet(8), wrong*10+ack(8),
			packet(8, b"\xc0\xdb", 0xdbdbdbc0))
		next_attempts = (attempts + int(not success)) & 0xffffffff
		step(pair, 2, 3 if success else (2 if next_attempts % 3 else 1), replies=[reply], expected=SYNC)
		require(pair.original.read(ATTEMPTS) == next_attempts)

	# Empty the input queue between the first and second availability
	# reads, including a loss immediately after an escape byte.
	for at in (4, 5):
		queue(pair)
		pair.write(LAST, 0)
		pair.write(STARTED, 0)
		pair.write(ATTEMPTS, 2)
		reads = {m: 0 for m in pair.machines}

		def available(m, *_):
			reads[m] += 1
			if reads[m] == at:
				m.write(TAIL, m.read(HEAD))
			return (m.read(HEAD)-m.read(TAIL)) & 1023

		with pair.intercept("usart1_available"):
			pair.mock("usart1_available", available)
			step(pair, 2, 1, replies=[b"\xc0\xdb\xdc\x01"], expected=SYNC)
			require(pair.original.read(ATTEMPTS) == 3)


def begin(pair):
	for phase, delta in product((3, 4), (0, 1, 14)):
		pair.write(LAST, (4-delta) & 0xffffffff)
		step(pair, phase, phase, now=4)
	for offset, size in product((0, 1234, 0xf000, 0x100000), (0, 1, 4095, 4096, 4097, 0x1f000, 0x20000, 0xffffffff)):
		queue(pair)
		pair.write(LAST, 985)
		pair.write(OFFSET, offset)
		pair.write(SIZE, size)
		step(pair, 3, 4, replies=[ack(2)], expected=begin_frame(offset, size))
		m = pair.original
		require(m.read(NUMBER) == 0 and m.read(PROGRESS) == 5 and not m.read(ERROR, 1))
	for error, reply in ((1, b""), (7, b"?"), (6, ack(8)), (3, packet(2))):
		pair.write(LAST, 0)
		step(pair, 3, 5, replies=[reply], expected=begin_frame(offset, size))
		require(pair.original.read(ERROR, 1) == error)


def stack_reads(pair):
	# A direct sector may target the transfer function's local packet.
	# Its stack offset varies with the compiler. Compare the sector/count
	# and the complete outgoing frame, and retain every non-stack address.
	for m in pair.machines:
		def read(machine, buf, sector, count, extra, original=m.handlers["q5_sd_read_blocks"]):
			result = original(machine, buf, sector, count, extra)
			if SP-4096 <= buf < SP:
				require(buf+count*512 <= SP and not buf % 4)
				machine.events[-1] = ("read", "packet", sector, count)
			return result
		m.handlers["q5_sd_read_blocks"] = read


def data(pair):
	with pair.intercept(*BLOCK_SERVICES):
		for kind, cluster_size in product((1, 2, 3), (1, 2)):
			chain, payload, sectors = fragmented(kind, cluster_size)
			prepare(pair, header(kind, size=cluster_size), sectors)
			stack_reads(pair)
			pair.write(JOB, descriptor(len(payload), start=chain[0]))
			pair.write(LOCKS, pack("<IIHH", VOLUME, 0, 0, 1))
			pair.write(SIZE, len(payload))
			pair.write(NUMBER, 0)
			pair.write(PROGRESS, 5)
			pair.write(LAST, 0)
			now = 1000
			for i in range(0, len(payload), 1024):
				index = i//1024
				step(pair, 4, 4, replies=[ack(3)], expected=data_frame(index, payload[i:i+1024]), now=now)
				require(pair.original.read(NUMBER) == index+1)
				now += 100
			step(pair, 4, 5, now=now)
			step(pair, 5, 0)
			require(not pair.original.read(JOB) and not pair.original.read(LOCKS))

		for n, (answers, result) in product((1, 511, 512, 513, 1023, 1024),
				(([b"", ack(3)], 0), ([packet(3), b"?", ack(3)], 0), ([ack(2)]*3, 6), ([packet(3)]*3, 3))):
			body = Random(0x4e160+n).randbytes(n)
			prepare(pair, header(size=2), {76: body[:512].ljust(512, b"\0"), 77: body[512:].ljust(512, b"\0")})
			stack_reads(pair)
			pair.write(JOB, descriptor(n))
			pair.write(SIZE, n)
			pair.write(NUMBER, 0)
			pair.write(LAST, 0)
			step(pair, 4, 5 if result else 4, replies=answers, expected=data_frame(0, body)*len(answers))
			require(pair.original.read(ERROR, 1) == result and pair.original.read(NUMBER) == 1)

		for failure in (76, 77):
			prepare(pair, header(size=1), {76: bytes(512), 10: b"\0"*4+b"\x03\0"+bytes(506)}, fail=("read", failure))
			stack_reads(pair)
			pair.write(JOB, descriptor(1024))
			pair.write(SIZE, 1024)
			pair.write(NUMBER, 0)
			pair.write(LAST, 0)
			step(pair, 4, 5)
			require(pair.original.read(ERROR, 1) == 4 and pair.original.read(NUMBER) == 1)


def verify(pair):
	pair.reset()
	clock_setup(pair)
	pair.call("serial_init")
	serial_ready(pair)
	connections(pair)
	sync(pair)
	begin(pair)
	data(pair)
