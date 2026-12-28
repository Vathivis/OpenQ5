"""Interrupt multi-block I/O before CMD12 and verify each retained sector."""
from itertools import product
from random import Random

from machine import require
from sd_blocks import LOCKS
from sd_board_browser import DONE, HANDLE, call, scratch
from sd_board_irq import END, ERRORS
from sd_board_mount import Volume, models, send
from sd_board_multi import PAYLOAD, MultiBoard, MultiChannel, exchange, mount, opened
from sd_board_stop_error import LENGTH, latched, read_back
from sd_card import ARG, COMPLETE, ERROR
from sd_reads import dma_value


class PartialChannel(MultiChannel):
	def transfer(self):
		status = super().transfer()
		write, sector, count, failed = self.transfers[-1]
		if failed:
			# Model a fault before the first block or after one whole sector.
			require(0 <= self.accepted < count and count > 1)
			if self.accepted:
				address = dma_value(self.m, 0x50)
				if write:
					self.blocks[sector] = bytes(self.m.cpu.mem_read(address, 512))
				else:
					self.m.write(address, self.blocks[sector])
		return status


class FaultBoard(MultiBoard):
	def attach(self, volume, kind, blocks, dma_first):
		super().attach(volume, kind, blocks, dma_first)
		self.disk = PartialChannel(self.m, kind, blocks, volume.total)
		self.injection = None
		self.faults = {}

	def start_multiple(self):
		if self.injection and self.disk.reg(ARG) == self.injection[0]:
			sector, self.fault, self.disk.accepted = self.injection
			self.injection = None
			self.failure = len(self.served)
			self.faults[self.failure] = (sector, self.fault)
		super().start_multiple()

	def check(self):
		if not self.faults:
			return super().check()
		require(not self.pending and not self.suspended and not self.multi and not self.stop_status)
		require(len(self.served) == len(self.disk.transfers))
		if not self.original:
			require(self.visits["q5_sdio_irq"] == len(self.served))
		count = 0
		for i, (flag, (_, sector, n, failed)) in enumerate(zip(self.served, self.disk.transfers, strict=True)):
			require(self.faults.get(i, (sector, END)) == (sector, flag))
			require(failed == (flag != END))
			count += int(n > 1)
		require(count == self.dma_done == len(self.stops)+len(self.faults))


def attempt(boards, data, rng, write, number, accepted, flag):
	m = opened(boards, 3 if write else 1)
	first = boards[0].volume.data+(m.read(HANDLE+16)-2)*4
	before = len(boards[0].stops)
	incoming = rng.randbytes(LENGTH) if write else b"\x7e"*LENGTH
	for b in boards:
		b.dma_first = bool(number)
		b.injection = (first+number*4, flag, accepted)
		b.m.write(PAYLOAD, incoming+b"\xcd"*4)
	operation = "file_write" if write else "file_read"
	call(boards, 1, operation, HANDLE, PAYLOAD, LENGTH, DONE)
	position = number*2048
	changed = position+accepted*512
	visible = incoming if write else data[:changed]+incoming[changed:]
	for b in boards:
		require(b.injection is None and b.served[-1] == flag)
		require(b.disk.transfers[-1] == (write, first+number*4, 4-number, True))
		require(len(b.stops) == before+number and not b.m.read(COMPLETE, 1))
		require(b.m.read(ERROR, 1) == ERRORS[flag] and b.m.read(HANDLE+6, 1) == (0x83 if write else 0x81))
		require(b.m.read(HANDLE+8) == b.m.read(DONE) == position and b.m.read(HANDLE+12) == LENGTH)
		require(b.u.mem_read(PAYLOAD, LENGTH+4) == visible+b"\xcd"*4)
	latched(boards, operation, position)
	expected = incoming[:changed]+data[changed:] if write else data
	read_back(boards, expected)
	return expected


def verify(sections, entries, raw=None, offsets=None):
	rng = Random(0x3b148)
	data = rng.randbytes(LENGTH)
	systems = list(models(sections, entries, raw, offsets))
	volume = Volume(5000, 4, 2048)
	boards = mount(systems, volume, 2, False, cls=FaultBoard)
	exchange(boards, data, True)
	with scratch(boards):
		for write, number, accepted in product((False, True), repeat=3):
			for flag in (2, 8, 16 if write else 32, 512):
				data = attempt(boards, data, rng, write, int(number), int(accepted), flag)
	send(boards, b"M114\n")
	for b in boards:
		require(len(b.faults) == 32 and not b.m.read(LOCKS))
		require(sum(command == 12 for command, _ in b.card.commands) == len(b.stops))
		b.check()
	board = boards[0]
	return dict(resets=1, commands=2, probes=board.probes, sdio=len(board.served),
		stops=len(board.stops), data_errors=len(board.faults), reopens=32)
