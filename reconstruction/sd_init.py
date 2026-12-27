"""Drive each initialization stage with synthetic SD, SDHC and MMC replies."""
from itertools import product
from random import Random

from machine import require
from sd_card import STATE, TYPE, MODE, RCA, POWER, CLOCK, ARG, CMD, INDEX, RESP, RESP2, RESP3, RESP4
from sd_card import STATUS, FIFO, reg
from sd_power import SENT, OK, CRC, TIMEOUT, READY, HIGH, LAST

ADDRESS = 0x6321
RX = 1 << 21
BLOCK_END = 1024
LOCKED = 1 << 25
AHB, APB, PC_HIGH, PD_LOW = 0x40021014, 0x40021018, 0x40011004, 0x40011400
CID = (0x12345678, 0x90abcdef, 0x11223344, 0x55667788)


def nvic(pair):
	if "q5_nvic_init" in pair.entries:
		return

	def configure(m, config, *_):
		record = m.read(config)
		require(record == 0x01010131)
		m.events.append(("nvic", 0, 4, record))

	pair.mock("nvic_init", configure)


def command_list(events):
	commands = []
	for op, address, _, value in events:
		if op != "write":
			continue
		if address == ARG:
			argument = value
		if address == CMD and value & 0x400:
			commands.append((value & 63, argument))
	return commands


class Card:
	def __init__(self, kind=2, *, version=4, delay=0, cold=True):
		self.kind = kind
		self.delay = delay
		self.ports = {STATUS: [], INDEX: [], RESP: [], RESP2: [], RESP3: [], RESP4: [], FIFO: []}
		self.commands = []
		self.csd = (version << 26 | 0x00010203, 0xabc90123, 0x456789ab, 0x98765432)
		if cold:
			self.reset()
			self.cmd(8, 0x1aa, flags=TIMEOUT if kind == 0 else OK, check=False)
			if not kind:
				self.reset()
			if kind in (3, 7):
				self.cmd(55, flags=TIMEOUT)
				self.reset(0xf0f0f0f0)
				self.reset()
				self.cmd(1, 0xc0ff8000, READY | (HIGH if kind == 7 else 0), check=False)
			else:
				self.cmd(55)
				self.cmd(55)
				self.cmd(41, 0x91100000 if kind == 0 else 0xd1100000,
					READY | (HIGH if kind == 2 else 0), check=False)

	def reset(self, arg=0):
		self.cmd(0, arg, flags=SENT, check=False)

	def cmd(self, index, argument=0, reply=None, *, flags=OK, returned=None, check=True, polls=None):
		self.commands.append((index, argument))
		self.ports[STATUS].extend([0]*self.delay+[flags] if polls is None else polls)
		if flags & (CRC | TIMEOUT):
			return
		if check:
			self.ports[INDEX].append(index if returned is None else returned)
			if returned is not None and returned != index:
				return
			if reply is None:
				reply = 0
		if isinstance(reply, tuple):
			for address, value in zip((RESP, RESP2, RESP3, RESP4), reply):
				self.ports[address].append(value)
		elif reply is not None:
			self.ports[RESP].append(reply)

	def identify(self, rca=ADDRESS):
		if self.kind != 4:
			self.cmd(2, 0, CID, check=False)
			if self.kind <= 7:
				self.cmd(3, 0, rca << 16)
			self.cmd(9, rca << 16, self.csd, check=False)

	def select(self, rca=ADDRESS, locked=False, skip=False):
		self.cmd(7, rca << 16)
		if not skip:
			self.ports[RESP].append(LOCKED if locked else 0)

	def scr(self, first=0x400, words=2, error=0, delay=0):
		for _ in range(delay):
			self.ports[STATUS].extend((0, 0))
		for word in (first, 0xdeadbeef)[:words]:
			self.ports[STATUS].extend((0, RX))
			self.ports[FIFO].append(word)
		if words < 2:
			self.ports[STATUS].append(error or BLOCK_END)
		for flag in (8, 2, 32, 512):
			self.ports[STATUS].append(error)
			if error & flag:
				break

	def wide(self, rca=ADDRESS, **kwargs):
		self.cmd(16, 8)
		self.cmd(55, rca << 16)
		self.cmd(51)
		self.scr(**kwargs)
		self.cmd(55, rca << 16)
		self.cmd(6, 2)

	def feed(self, pair):
		for address, values in self.ports.items():
			if values:
				pair.feed(address, values)

	def run(self, pair, expected, *, start_type=99, power=None):
		rng = Random(0x396d4+self.kind)
		pair.write(STATE, rng.randbytes(136))
		pair.write(TYPE, bytes((start_type, 0xaa)))
		pair.write(RCA, ADDRESS)
		for address in (AHB, APB, PC_HIGH, PD_LOW):
			reg(pair, address, rng.getrandbits(32))
		if power is not None:
			pair.feed(POWER, [power])
		self.feed(pair)
		code = pair.call("sd_init", results=1, limit=2000000)
		require(code == expected, code, expected, self.commands)
		m = pair.original
		require(command_list(m.events) == self.commands)
		require(m.read(MODE, 1) == (0xaa if expected else 1))
		if "q5_nvic_init" not in pair.entries:
			require(("nvic", 0, 4, 0x01010131) in m.events)
		else:
			require(("write", 0xe000e104, 4, 1 << 17) in m.events)
			require(any(event[:3] == ("write", 0xe000e431, 1) for event in m.events))


def success(pair):
	for kind, version, rca, delay in product((0, 1, 2, 3, 7), (0, 3, 4, 15), (0, ADDRESS, 65535), (0, 2)):
		card = Card(kind, version=version, delay=delay)
		card.identify(rca)
		narrow = kind in (3, 7) and version < 4
		card.select(rca, skip=narrow)
		if not narrow:
			card.wide(rca, delay=delay)
		card.run(pair, 0)
		m = pair.original
		require(m.read(TYPE, 1) == kind and m.read(RCA) == rca)
		require(m.read(STATE+84, 3) == (kind << 16) | rca)
		require([m.read(STATE+88+4*i) for i in range(4)] == list(card.csd))
		require([m.read(STATE+104+4*i) for i in range(4)] == list(CID))
		require(("write", CLOCK, 4, 0x104 if narrow else 0x904) in m.events)


def negotiation_errors(pair):
	for kind, initial in product((0, 2, 3, 7), (0, 3)):
		card = Card(kind)
		card.run(pair, 0 if kind == 3 else 37, start_type=initial, power=0)
	for start, error in product((0, 3), (CRC, TIMEOUT)):
		card = Card(cold=False)
		card.reset()
		card.cmd(8, 0x1aa, flags=TIMEOUT, check=False)
		card.reset()
		card.cmd(55)
		card.cmd(55, flags=error)
		card.run(pair, 0 if start == 3 else 1 if error == CRC else 3, start_type=start)
	for index, flags, code in ((2, CRC, 1), (2, TIMEOUT, 3), (3, CRC, 1), (3, TIMEOUT, 3),
			(9, CRC, 1), (9, TIMEOUT, 3), (9, TIMEOUT | CRC, 3)):
		for kind in (2, 3, 7):
			card = Card(kind)
			if index != 2:
				card.cmd(2, 0, CID, check=False)
			if index == 9:
				card.cmd(3, 0, ADDRESS << 16)
			card.cmd(index, ADDRESS << 16 if index == 9 else 0, flags=flags)
			card.run(pair, 0 if kind == 3 else code)
	for bits, code in ((0x2000, 19), (0x4000, 16), (0x8000, 15), (0xe000, 19), (0xc000, 16), (None, 16)):
		card = Card()
		card.cmd(2, 0, CID, check=False)
		card.cmd(3, 0, bits, returned=0 if bits is None else 3)
		card.run(pair, code)
	for index, final in product((2, 9), (0, OK, CRC)):
		card = Card()
		if index == 9:
			card.cmd(2, 0, CID, check=False)
			card.cmd(3, 0, ADDRESS << 16)
		card.cmd(index, ADDRESS << 16 if index == 9 else 0, None if final else CID, check=False, polls=LAST+[final])
		if not final:
			card.cmd(7 if index == 9 else 3, ADDRESS << 16 if index == 9 else 0, flags=TIMEOUT)
		card.run(pair, 3)


def width_errors(pair):
	stages = ((7, ADDRESS << 16), (16, 8), (55, ADDRESS << 16), (51, 0), (55, ADDRESS << 16), (6, 2))
	for kind, stop, error in product((2, 3, 7), range(len(stages)), (1, 3, 8, 16)):
		card = Card(kind)
		card.identify()
		for i, (index, arg) in enumerate(stages):
			if i == stop:
				card.cmd(index, arg, 8 if error == 8 else 0, flags={1: CRC, 3: TIMEOUT}.get(error, OK),
					returned=0 if error == 16 else None)
				break
			if not i:
				card.select()
			else:
				card.cmd(index, arg)
				if index == 51:
					card.scr()
		card.run(pair, 0 if kind == 3 else error)
	for kind in (0, 1, 2, 3, 7):
		card = Card(kind)
		card.identify()
		card.select(locked=True)
		card.run(pair, 0 if kind == 3 else 14)
	for kind, words, (flag, code) in product((2, 3, 7), range(3), ((8, 4), (2, 2), (32, 6), (512, 7),
			(0x22a, 4), (0, 37))):
		card = Card(kind)
		card.identify()
		card.select()
		for cmd, arg in stages[1:4]:
			card.cmd(cmd, arg)
		card.scr(first=0, words=words, error=flag)
		card.run(pair, 0 if kind == 3 else code)


def uncommon_types(pair):
	# The stock power routine normally yields only 0, 1, 2, 3 or 7.
	with pair.intercept("sd_power_on"):
		def supplied(m, *_):
			m.write(POWER, 3)
			return 0
		pair.mock("sd_power_on", supplied)
		for kind in (4, 5, 6, 8, 255):
			card = Card(kind, cold=False)
			address = ADDRESS if kind <= 7 else 1
			card.identify(address)
			card.select(address, skip=kind != 5)
			if kind == 5:
				card.wide(address)
			card.run(pair, 0, start_type=kind)


def verify(pair):
	pair.reset()
	nvic(pair)
	success(pair)
	negotiation_errors(pair)
	width_errors(pair)
	uncommon_types(pair)
