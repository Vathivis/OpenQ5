"""Verify the SDIO write path, including real file calls and timeout recovery."""
from itertools import product
from random import Random
from struct import pack

from machine import require
from sd_card import RCA, STOP, STATUS, RESP, INDEX, FIFO, reg
from sd_init import ADDRESS, BLOCK_END, LOCKED, Card, command_list, nvic
from sd_power import CRC, OK, TIMEOUT, packed_ports
from sd_reads import BUF, SCRATCH, LBA, TC, END, FAILURES, arg, prepare, dma_replies, dma_value

TX = 1 << 14
RCA_ARG = ADDRESS << 16
POST_ERRORS = (({"flags": CRC | TIMEOUT}, 1), ({"flags": CRC}, 1), ({"flags": TIMEOUT}, 3), ({"returned": 47}, 16))


def before(card, sector, count, *, delay=0, fail=0, failure=None):
	card.ports[RESP].append(0)
	commands = [(16, 512)]
	if count == 1:
		commands += [(13, RCA_ARG)]*(1+delay)+[(24, arg(card.kind, sector))]
	elif count and (count*512 & 0xffffffff) < 0x2000000:
		if card.kind <= 2:
			commands += [(55, RCA_ARG), (23, count)]
		commands += [(25, arg(card.kind, sector))]
	for i, (command, argument) in enumerate(commands, 1):
		if i == fail:
			card.cmd(command, argument, **failure)
			return
		card.cmd(command, argument)
		if command == 13:
			card.ports[RESP].append(0x100 if i == 2+delay else 0)


def after(card, states=(4,), failure=None):
	for state in states:
		card.cmd(13, RCA_ARG, (state << 9) | 8)
	if failure:
		card.cmd(13, RCA_ARG, **failure)


def poll(card, count, bursts, *, errors=(), stop=True, failure=None):
	flags = card.ports[STATUS]
	flags.extend([0, 0]+[0, TX]*bursts)
	flags.append(END if count > 1 else BLOCK_END)
	if errors:
		flags.extend(errors)
		return
	flags.extend([0]*4)
	if count > 1:
		flags.append(END if stop else 0)
		if stop and card.kind <= 2:
			card.cmd(12, **(failure or {}))


def fifo_bytes(m):
	return b"".join(pack("<I", value) for op, address, _, value in m.events if op == "write" and address == FIFO)


def run(pair, card, count, code, *, address=BUF, sector=LBA, mode=0, data=b"", dma=(), sent=b"", limit=250000):
	prepare(pair, card.kind, mode)
	pair.write(RCA, 0x841d0000 | ADDRESS)
	if data:
		pair.write(address, data)
	card.feed(pair)
	if dma:
		dma_replies(pair, dma)
	result = pair.call("sd_write_blocks", address, sector, count, results=1, limit=limit)
	m = pair.original
	require(result == code, result, code, card.commands)
	require(command_list(m.events) == card.commands, command_list(m.events), card.commands)
	require(fifo_bytes(m) == sent)
	if data:
		require(m.cpu.mem_read(address, len(data)) == data)
		if address & 3:
			require(m.cpu.mem_read(SCRATCH, 512) == data[-512:])
	if dma:
		require(dma_value(m, 0x44) == 0xa59c3a9f)
		require(dma_value(m, 0x50) == (SCRATCH if address & 3 else address))
		require(dma_value(m, 0x48) == (128 if address & 3 else count*128 & 0xffffffff))
		require(m.read(STOP, 1) == int(count > 1 and not address & 3))


def boundaries(pair):
	for count in (0, 1, 2, 0xffff, 0xffffffff):
		run(pair, Card(cold=False), count, 38, address=0)
	run(pair, Card(cold=False), 0, 0, address=BUF+1)
	for kind, count in product((0, 2, 3, 7), (0, 1, 2, 0xffff, 0x10000, 0x7fffff, 0x800000, 0x800001, 0xffffffff)):
		card = Card(kind, cold=False)
		before(card, LBA, count)
		error = 38 if (count*512 & 0xffffffff) >= 0x2000000 else 0
		if not error:
			after(card)
		run(pair, card, count, error, mode=255)
	for address, count in ((BUF, 0), (BUF, 1), (BUF, 2), (BUF+1, 1)):
		card = Card(cold=False)
		card.ports[RESP].append(LOCKED)
		run(pair, card, count, 14, address=address)
		for stage, (failure, code) in product(range(1, (1, 5, 4)[count]+1), FAILURES):
			card = Card(delay=1, cold=False)
			before(card, LBA, count, delay=2, fail=stage, failure=failure)
			run(pair, card, count, code, address=address)
		for states, (failure, code) in product(((), (6,), (7, 6, 7)), POST_ERRORS):
			card = Card(delay=6, cold=False)
			before(card, LBA, count)
			if count:
				poll(card, count, 0)
			after(card, states, failure)
			run(pair, card, count, code, address=address)
	for state in range(16):
		if state not in (6, 7):
			card = Card(cold=False)
			before(card, LBA, 1, delay=3)
			after(card, (7, 6, 6, 7, state))
			run(pair, card, 1, 0, mode=3)


def fifo(pair):
	rng = Random(0x3b148)
	for kind, count, sector, extra in product((0, 1, 2, 3, 4, 7, 255), (1, 2, 4), (0, 1, LBA, 0xffffffff),
			(-1, 0, 1)):
		card = Card(kind, delay=1, cold=False)
		before(card, sector, count, delay=2)
		data = rng.randbytes(512*count)
		poll(card, count, 16*count+extra, stop=bool(sector))
		after(card, (6, 7, 4))
		run(pair, card, count, 0, sector=sector, data=data, sent=data[:(count*16+extra)*32])
		require(pair.original.read(STOP, 1) == (0 if count == 1 else 43))
	for address, count in ((BUF, 1), (BUF, 3), (BUF+2, 1)):
		for i, (flag, code) in enumerate(((8, 4), (2, 2), (16, 5), (512, 7))):
			for value in (flag, 0x21a):
				card = Card(cold=False)
				before(card, LBA, count)
				data = rng.randbytes(count*512)
				poll(card, count, 2, errors=[0]*i+[value])
				run(pair, card, count, code, address=address, data=data, sent=data[:64])
	for failure, code in FAILURES:
		card = Card(cold=False)
		before(card, LBA, 3)
		poll(card, 3, 0, failure=failure)
		run(pair, card, 3, code)


def dma_writes(pair):
	rng = Random(0x3c0be)
	for kind, count, delay, error in product((0, 1, 2, 3, 7), (1, 2, 4), (0, 1, 9), (0, 1, 7, 128, 255)):
		card = Card(kind, cold=False)
		before(card, LBA, count)
		if not error:
			after(card, (7, 6, 7, 0))
		data = rng.randbytes(count*512)
		run(pair, card, count, error, dma=[0]*delay+[(TC, 1, error, data)], mode=1, data=data)
	for count in (1, 2, 0xffff, 0x800000, 0x800001, 0x1800001):
		card = Card(cold=False)
		before(card, LBA, count)
		after(card)
		run(pair, card, count, 0, mode=1, dma=[(0, 1, 0, None), 0, TC])
		card = Card(cold=False)
		before(card, LBA, count)
		run(pair, card, count, 5, mode=1, dma=[(TC, 0, 5, None)])


def unaligned(pair):
	rng = Random(0x3b18c)
	for kind, skew, mode, count in product((0, 2, 7), range(1, 4), (0, 1), (1, 2, 4)):
		card = Card(kind, cold=False)
		data = rng.randbytes(512*count)
		events = []
		for i in range(count):
			before(card, LBA, 1, delay=i)
			if mode:
				events.append((TC, 1, 0, data[512*i:512*i+512]))
			else:
				poll(card, 1, 16)
			after(card)
		run(pair, card, count, 0, address=BUF+skew, mode=mode, data=data, dma=events, sent=b"" if mode else data)
	for failures in product((False, True), repeat=3):
		card = Card(cold=False)
		data = rng.randbytes(1536)
		sent = b""
		for i, fail in enumerate(failures):
			before(card, LBA, 1, fail=int(fail), failure={"flags": CRC})
			if not fail:
				poll(card, 1, 16)
				after(card)
				sent += data[512*i:512*i+512]
		run(pair, card, 3, int(failures[-1]), address=BUF+3, data=data, sent=sent)


def no_interrupt(pair):
	for address, count in ((BUF, 1), (BUF+3, 1), (BUF, 2)):
		card = Card(cold=False)
		before(card, LBA, count)
		run(pair, card, count, 4, address=address, dma=[TC], mode=1, limit=3000000)


def dma_timeout(pair):
	# A timeout in the channel wait reinitializes the card. A timeout in
	# the later interrupt wait leaves it configured.
	for address, count in ((BUF, 1), (BUF+1, 1), (BUF, 2)):
		for polls, flags in ((0x1fffe, TC), (0x1ffff, TC), (0x1ffff, 0)):
			prepare(pair, 2, 1)
			nvic(pair)
			pair.write(RCA, ADDRESS)
			card = Card(cold=False)
			before(card, LBA, count)
			if polls == 0x1fffe:
				after(card)
			else:
				restart = Card()
				if flags:
					restart.identify()
					restart.select()
					restart.wide()
				else:
					restart.cmd(2, flags=TIMEOUT)
				for port, values in restart.ports.items():
					card.ports[port].extend(values)
				card.commands.extend(restart.commands)
			card.feed(pair)
			dma_replies(pair, [0]*polls+[(flags, 1, 0, None)])
			code = pair.call("sd_write_blocks", address, LBA, count, results=1, limit=5000000)
			require(code == (0 if polls == 0x1fffe else 4))
			require(command_list(pair.original.events) == card.commands)


def verify_limits(pair):
	no_interrupt(pair)
	dma_timeout(pair)
	# Maximum initial CMD13 polling count. All reads and writes are still
	# compared. Pack the two large peripheral traces to reduce memory use.
	with packed_ports(pair):
		prepare(pair, 2, 0)
		reg(pair, STATUS, OK)
		reg(pair, RESP, 0)
		pair.feed(INDEX, [16]+[13]*0x100000)
		require(pair.call("sd_write_blocks", BUF, LBA, 1, results=1, limit=0) == 41)


def verify(pair):
	boundaries(pair)
	fifo(pair)
	dma_writes(pair)
	unaligned(pair)
