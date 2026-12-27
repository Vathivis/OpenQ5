"""Drive complete block reads with synthetic card replies and DMA2 channel 4."""
from collections import deque
from itertools import product
from random import Random
from struct import unpack

from machine import require
from sd_blocks import VOLUME, header
from sd_card import STATE, TYPE, STOP, ERROR, COMPLETE, RESP, STATUS, CLEAR, FIFO, MASK, BANK, reg
from sd_init import Card, BLOCK_END, LOCKED, RX, command_list, nvic
from sd_files import FILE, DONE, FLAGS, POSITION, descriptor, fragmented
from sd_open import SAMPLE, boot_volume, opened, read, close
from sd_power import CRC, TIMEOUT, packed_ports

BUF, SCRATCH = 0x20005000, STATE+0x84
DMA, TC = 0x40020400, 0x2000
HALF, END = 1 << 15, 256
LBA = 0xe7d17421
FAILURES = (({"flags": TIMEOUT}, 3), ({"flags": CRC}, 1), ({"flags": CRC | TIMEOUT}, 3),
	({"returned": 47}, 16), ({"reply": 0x80000008}, 8))


def arg(kind, sector):
	return sector if kind == 2 else sector*512 & 0xffffffff


def prepare(pair, kind, mode):
	pair.reset()
	pair.write(TYPE, bytes((kind, mode, 43, 61, 97)))
	pair.write(SCRATCH, b"\x5c"*512)
	pair.write(BUF-4, b"\xa3"*4104)
	for address, value in ((MASK, 0x5234aa50), (CLEAR, 0x52000001), (DMA+4, 0x5ab7), (DMA+0x44, 0xa59c57af)):
		reg(pair, address, value)


def dma_value(m, offset):
	start = DMA-BANK+offset
	return int.from_bytes(m.banks[BANK][start:start+4], "little")


class DmaReplies(deque):
	"""Apply one synthetic device event per DMA status read on each machine."""
	def __init__(self, m, events):
		super().__init__(events)
		self.m = m

	def popleft(self):
		event = super().popleft()
		if isinstance(event, int):
			return event
		flags, complete, error, data = event
		m = self.m
		if data:
			require(dma_value(m, 0x4c) == FIFO and dma_value(m, 0x48)*4 == len(data))
			address = dma_value(m, 0x50)
			if dma_value(m, 0x44) & 16:
				require(m.cpu.mem_read(address, len(data)) == data)
			else:
				m.write(address, data)
		m.write(ERROR, error, 1)
		m.write(COMPLETE, complete, 1)
		return flags


def dma_replies(pair, events):
	for m in pair.machines:
		m.inputs[DMA] = DmaReplies(m, events)


def begin(card, sector, count):
	card.ports[RESP].append(0)
	card.cmd(16, 512)
	if count and (count*512 & 0xffffffff) < 0x2000000:
		card.cmd(17 if count == 1 else 18, arg(card.kind, sector))


def poll(card, count, data=b"", *, tail=0, stop=True, failure=None, errors=()):
	flags = card.ports[STATUS]
	words = len(data)//4
	require(words >= tail and (words-tail) % 8 == 0)
	flags.extend([0, 0]+[0, HALF]*((words-tail)//8))
	card.ports[FIFO].extend(unpack(f"<{words}I", data))
	flags.append(END if count > 1 else BLOCK_END)
	if errors:
		flags.extend(errors)
		return
	flags.extend([0]*4+[RX]*tail+[0])
	if count > 1:
		flags.append(END if stop else 0)
		if stop and card.kind <= 2:
			card.cmd(12, **(failure or {}))


def run(pair, card, count, code, *, address=BUF, sector=LBA, dma=(), mode=0, expect=None):
	prepare(pair, card.kind, mode)
	card.feed(pair)
	if dma:
		dma_replies(pair, dma)
	result = pair.call("sd_read_blocks", address, sector, count, results=1)
	m = pair.original
	require(result == code, result, code, card.commands)
	require(command_list(m.events) == card.commands, command_list(m.events), card.commands)
	if expect is not None:
		require(m.cpu.mem_read(address, len(expect)) == expect)
		require(m.read(address-1, 1) == m.read(address+len(expect), 1) == 0xa3)
	if dma:
		require(dma_value(m, 0x44) == 0xa59c3a8f)
		require(dma_value(m, 0x50) == (SCRATCH if address & 3 else address))
		require(dma_value(m, 0x48) == (128 if address & 3 else count*128 & 0xffffffff))
		require(m.read(STOP, 1) == int(count > 1 and not address & 3))


def boundaries(pair):
	run(pair, Card(cold=False), 1, 38, address=0)
	for address in (0, BUF, BUF+1):
		for count in (0, 2, 0xffff, 0x10000, 0x7fffff, 0x800000, 0x800001, 0xffffffff):
			if address & 3 and count:
				continue
			card = Card(cold=False)
			if not address & 3:
				begin(card, LBA, count)
			run(pair, card, count, 38 if count*512 & 0xffffffff >= 0x2000000 else 0, address=address, mode=3)
	for address, count in ((BUF, 0), (BUF, 1), (BUF, 2), (BUF+1, 1)):
		card = Card(cold=False)
		card.ports[RESP].append(LOCKED)
		run(pair, card, count, 14, address=address)
		for stage, (failure, code) in product(range(3 if count > 1 else 1+count), FAILURES):
			card = Card(cold=False, delay=1)
			card.ports[RESP].append(0x20)
			card.cmd(16, 512, **(failure if not stage else {}))
			if stage:
				card.cmd(17 if count == 1 else 18, LBA, **(failure if stage == 1 else {}))
			if stage == 2:
				poll(card, count, failure=failure)
			run(pair, card, count, code, address=address)


def fifo(pair):
	rng = Random(0x3a7bc)
	for kind, count, sector, tail in product((0, 1, 2, 3, 4, 7, 255), (1, 2, 3), (0, 1, LBA, 0xffffffff),
			(0, 1, 3, 4, 5, 8, 9)):
		card = Card(kind, delay=2, cold=False)
		begin(card, sector, count)
		payload = rng.randbytes((count*128-8+tail)*4)
		poll(card, count, payload, tail=tail, stop=bool(sector))
		run(pair, card, count, 0, sector=sector, expect=payload)
	for address, count in ((BUF, 1), (BUF, 3), (BUF+2, 1)):
		for i, (flag, code) in enumerate(((8, 4), (2, 2), (32, 6), (512, 7))):
			for value in (flag, 0x22a):
				card = Card(cold=False)
				begin(card, LBA, count)
				poll(card, count, rng.randbytes(32), errors=[0]*i+[value])
				run(pair, card, count, code, address=address)


def dma_reads(pair):
	rng = Random(0x40020400)
	for kind, count, delay, error in product((0, 1, 2, 3, 7), (1, 2, 4), (0, 1, 9), (0, 1, 7, 128, 255)):
		card = Card(kind, cold=False)
		begin(card, LBA, count)
		data = rng.randbytes(count*512)
		run(pair, card, count, error, dma=[0]*delay+[(TC, 1, error, data)], mode=1, expect=data)
	for flags, complete, error in ((0, 1, 0), (0, 0, 6), (TC, 0, 0), (TC, 0, 130)):
		card = Card(cold=False)
		begin(card, LBA, 1)
		run(pair, card, 1, error, mode=1, dma=[(flags, complete, error, None)])
		card = Card(cold=False)
		begin(card, LBA, 3)
		run(pair, card, 3, error, mode=1, dma=[(0, complete or not error, error, None), 0, TC])
	for count in (0xffff, 0x800000, 0x800001, 0x1800001):
		card = Card(cold=False)
		begin(card, LBA, count)
		run(pair, card, count, 0, mode=1, dma=[(TC, 1, 0, None)])


def unaligned(pair):
	rng = Random(0x20001acc)
	for kind, skew, mode, count in product((0, 2, 7), range(1, 4), (0, 1), (1, 2, 4)):
		card = Card(kind, cold=False)
		data = rng.randbytes(512)
		for _ in range(count):
			begin(card, LBA, 1)
			if not mode:
				poll(card, 1, data)
		run(pair, card, count, 0, address=BUF+skew, mode=mode,
			dma=[(TC, 1, 0, data)]*count if mode else (), expect=data*count)
	for failures in product((False, True), repeat=3):
		card = Card(cold=False)
		scratch = b"\x5c"*512
		expected = b""
		for fail in failures:
			if fail:
				card.ports[RESP].append(0)
				card.cmd(16, 512, flags=CRC)
			else:
				begin(card, LBA, 1)
				scratch = rng.randbytes(512)
				poll(card, 1, scratch)
			expected += scratch
		run(pair, card, 3, int(failures[-1]), address=BUF+3, expect=expected)


def dma_sectors(pair, card, blocks, sequence):
	for sector in sequence:
		begin(card, sector, 1)
	card.feed(pair)
	dma_replies(pair, [(TC, 1, 0, blocks[sector]) for sector in sequence])


def through_file(pair):
	# No simulated block API. Exercise disk init, mount and open in one call.
	for clusters, partition, kind in product((1000, 5000, 90000), (0, 2048), (0, 1, 2)):
		pair.reset()
		nvic(pair)
		require(pair.call("volume_register", 1, VOLUME, results=1) == 0)
		fat, blocks = boot_volume(clusters, partition=partition)
		card = Card(kind)
		card.identify()
		card.select()
		card.wide()
		*metadata, sector = sorted(blocks)
		dma_sectors(pair, card, blocks, metadata)
		require(opened(pair) == 0)
		require(command_list(pair.original.events) == card.commands)
		require(pair.original.read(VOLUME, 1) == fat)
		card = Card(kind, cold=False)
		dma_sectors(pair, card, blocks, [sector])
		read(pair, SAMPLE[:5], 5)
		require(command_list(pair.original.events) == card.commands)
		read(pair, SAMPLE[5:], 512)
		require(not pair.original.events)
		close(pair)


def through_clusters(pair):
	for kind, size, mode, fail in product((1, 2, 3), (2, 4), (0, 1), (False, True)):
		chain, data, sectors = fragmented(kind, size)
		prepare(pair, 2, mode)
		pair.write(VOLUME, header(kind, size=size))
		pair.write(FILE, descriptor(len(data), start=chain[0]))
		bases = [76+size*(cluster-2) for cluster in chain]
		# FAT12 uses sectors 10/11 and 11/12. Sector 11 stays in the window.
		requests = [(bases[0], size), (10, 1)]
		if kind == 1:
			requests.append((11, 1))
		requests.append((bases[1], size))
		if not fail:
			requests.extend(((11 if kind == 2 else 12, 1), (bases[2], size-1), (bases[2]+size-1, 1)))
		card = Card(cold=False)
		events = []
		for sector, count in requests:
			begin(card, sector, count)
			payload = b"".join(sectors[sector+i] for i in range(count))
			bad = fail and sector == bases[1]
			if mode:
				events.append((TC, 1, 2 if bad else 0, None if bad else payload))
			elif bad:
				poll(card, count, errors=[0, 2])
			else:
				poll(card, count, payload)
		card.feed(pair)
		if mode:
			dma_replies(pair, events)
		result = pair.call("file_read", FILE, BUF, 0xffffffff, DONE, results=1, limit=500000)
		m = pair.original
		require(result == int(fail) and bool(m.read(FLAGS, 1) & 128) == fail)
		expected = data[:size*512] if fail else data
		require(m.read(DONE) == m.read(POSITION) == len(expected))
		require(m.cpu.mem_read(BUF, len(expected)) == expected)
		require(command_list(m.events) == card.commands)


def verify_limits(pair):
	# On the last poll even a set DMA completion bit returns a timeout.
	with packed_ports(pair):
		for address, count in ((BUF, 1), (BUF+1, 1), (BUF, 2)):
			for polls, flags in ((0x1fffe, TC), (0x1ffff, TC), (0x1ffff, 0)):
				prepare(pair, 2, 1)
				card = Card(cold=False)
				begin(card, LBA, count)
				card.feed(pair)
				dma_replies(pair, [0]*polls+[(flags, 1 if flags else 0, 0, None)])
				result = pair.call("sd_read_blocks", address, LBA, count, results=1, limit=4000000)
				require(result == (0 if polls == 0x1fffe else 4))


def verify(pair):
	boundaries(pair)
	fifo(pair)
	dma_reads(pair)
	unaligned(pair)
	through_file(pair)
	through_clusters(pair)
