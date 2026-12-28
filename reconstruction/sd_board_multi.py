"""Compare multi-sector DMA, SDIO completion and CMD12 on a mounted board."""
from collections import Counter, deque
from random import Random

from unicorn import arm_const as arm

from machine import require
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import DONE, HANDLE, SOURCE, BrowserBoard, call, scratch
from sd_board_irq import Channel, END, ERRORS, TRANSFER, InterruptBoard
from sd_board_mount import MountedBoard, Volume, compare, models, send
from sd_card import ARG, CLEAR, COMPLETE, CONTROL, ERROR, FIFO, INDEX, LENGTH, MASK, RESP, STATUS, STOP
from sd_power import OK
from sd_reads import TC, arg, dma_value

PAYLOAD = 0x2000dc00
NAME = b"1:/Block test.gcode"
STATIC = 0x5ff


class MultiChannel(Channel):
	def transfer(self):
		m = self.m
		words = dma_value(m, 0x48)
		if words == 128:
			return super().transfer()
		count = words//128
		buffer = dma_value(m, 0x50)
		control = dma_value(m, 0x44)
		write = bool(control & 16)
		lba = self.reg(ARG)
		sector = lba if self.kind == 2 else lba//512
		require(1 < count <= self.capacity-sector and words == count*128)
		require(lba == arg(self.kind, sector) and self.index() == (25 if write else 18))
		require(self.reg(LENGTH) == 512*count and dma_value(m, 0x4c) == FIFO)
		require(self.reg(CONTROL) & 8 and control & 1 and not buffer & 3)
		require(m.read(STOP, 1) == 1 and not m.read(ERROR, 2))
		self.transfers.append((write, sector, count, self.fail))
		if not self.fail:
			for i in range(count):
				if write:
					self.blocks[sector+i] = bytes(m.cpu.mem_read(buffer+512*i, 512))
				else:
					m.write(buffer+512*i, self.blocks.get(sector+i, bytes(512)))
		return TC


class MultiBoard(InterruptBoard):
	# Borrow the isolated frame at the print poll. No panel service is needed.
	call = BrowserBoard.call

	def attach(self, volume, kind, blocks, dma_first):
		self.attach_irq(volume, kind, blocks)
		self.disk = MultiChannel(self.m, kind, blocks, volume.total)
		self.probes = 0
		self.dma_first = dma_first
		self.multi = False
		self.stops = []
		self.dma_done = 0
		self.stop_status = deque()

	def stop_reply(self, write, sector, count):
		# Two idle samples followed by a response for command 12.
		return OK, 12, 0x900, 0

	def answer(self, port):
		if self.multi and self.suspended and self.disk.index() == 12:
			if port == STATUS:
				return self.stop_status.popleft()
			require(not self.stop_status and port in (INDEX, RESP))
			return self.reply_index if port == INDEX else self.reply_word
		return super().answer(port)

	def start_multiple(self):
		self.multi = True
		self.flag = self.fault if len(self.served) == self.failure else END
		self.clear, self.mask = self.disk.reg(CLEAR), self.disk.reg(MASK)
		require(self.mask & self.flag and not self.stop_status)
		self.disk.fail = self.flag != END
		require(MountedBoard.transfer(self) == TC and not self.m.read(ERROR, 2))
		write, sector, count, failed = self.disk.transfers[-1]
		require(count > 1)
		self.expected = ERRORS[self.flag]
		if failed:
			return
		ack, self.reply_index, self.reply_word, self.expected = self.stop_reply(write, sector, count)
		self.stop_status.extend((0, 0, ack))
		if ack & 4:
			self.clear = 4
		elif ack & 1:
			self.clear = 1
		elif self.reply_index == 12:
			self.clear = STATIC
		commands = self.card.commands
		if write:
			program = commands.pop()
			require(program[0] == 13)
		commands.append((12, 0))
		if write and not self.expected:
			commands.append(program)

	def transfer(self):
		status = super().transfer()
		if not self.m.read(STOP, 1):
			return status
		if not status and self.dma_first:
			self.start_multiple()
			status = TC
		if status:
			self.dma_done += 1
		return status

	def schedule(self, u, pc, width, user):
		if self.multi and self.suspended:
			if pc != self.return_pc:
				return
			require(u.reg_read(arm.UC_ARM_REG_SP) == self.sp-32 and not self.stop_status)
			require(self.disk.reg(CLEAR) == self.clear | self.flag)
			require(self.disk.reg(MASK) == self.mask & ~TRANSFER)
			require(self.m.read(ERROR, 1) == self.expected and self.m.read(COMPLETE, 1) == (self.flag == END))
			if self.flag == END:
				require(self.disk.index() == 12 and not self.disk.reg(ARG))
				self.stops.append((*self.disk.transfers[-1][:3], self.expected))
			self.served.append(self.flag)
			u.context_restore(self.suspended)
			self.suspended = None
			self.multi = False
			return
		if not self.pending or not self.m.read(STOP, 1):
			return super().schedule(u, pc, width, user)
		self.pending = False
		require(not u.reg_read(arm.UC_ARM_REG_PRIMASK))
		if not self.dma_first:
			self.start_multiple()
		require(self.multi and not self.suspended)
		self.sp = u.reg_read(arm.UC_ARM_REG_SP)
		self.return_pc = pc
		self.suspended = u.context_save()
		u.reg_write(arm.UC_ARM_REG_SP, self.sp-32)
		u.reg_write(arm.UC_ARM_REG_LR, pc | 1)
		u.reg_write(arm.UC_ARM_REG_PC, self.entries["q5_sdio_irq"] | 1)

	def check(self):
		super().check()
		require(not self.multi and not self.stop_status)
		multiple = [t for t in self.disk.transfers if t[2] > 1]
		require(self.dma_done == len(multiple))
		require(len(self.stops) == sum(not t[3] for t in multiple))


def mount(systems, volume, kind, dma_first, old=None, cls=MultiBoard):
	boards = []
	for i, (code, entries, raw) in enumerate(systems):
		image = bytes(old[i].eeprom) if old else bytes(2048)
		blocks = old[i].disk.blocks if old else volume.blocks
		board = cls(code, entries, image, kind == 2, raw)
		board.attach(volume, kind, blocks, dma_first)
		board.start(0x5c if old else 0x69)
		board.check()
		require(board.m.read(VOLUME, 1) == volume.fat and board.m.read(VOLUME+2, 1) == volume.size)
		require(not board.m.read(LOCKS) and board.disk.blocks == blocks and not board.stops)
		boards.append(board)
	compare(boards, "mount for multi-block I/O")
	return boards


def opened(boards, mode):
	for b in boards:
		b.m.write(SOURCE, NAME+b"\0")
	m = call(boards, 0, "file_open", HANDLE, SOURCE, mode)
	require(m.read(HANDLE) == m.read(LOCKS) == VOLUME and not m.read(HANDLE+8))
	return m


def close(boards):
	m = call(boards, 0, "file_close", HANDLE)
	require(not m.read(HANDLE) and not m.read(LOCKS))


def exchange(boards, payload, write):
	vol = boards[0].volume
	size = vol.size
	blocks = (size, min(size, 3))
	with scratch(boards):
		m = opened(boards, 7 if write else 1)
		require(m.read(HANDLE+12) == (0 if write else len(payload)))
		for b in boards:
			buffer = payload if write else b"\x7e"*len(payload)
			b.m.write(PAYLOAD-4, b"\xcd"*4+buffer+b"\xcd"*4)
		call(boards, 0, "file_write" if write else "file_read", HANDLE, PAYLOAD, len(payload)+int(not write), DONE)
		require(m.read(HANDLE+8) == m.read(HANDLE+12) == m.read(DONE) == len(payload))
		first = vol.data+(m.read(HANDLE+16)-2)*size
		for b in boards:
			require(b.u.mem_read(PAYLOAD-4, len(payload)+8) == b"\xcd"*4+payload+b"\xcd"*4)
			expect = [(write, first+i*size, n, 0) for i, n in enumerate(blocks)]
			require(b.stops == expect, b.stops, expect)
			require(b.m.read(HANDLE+6, 1) & 0x40 == (0x40 if write else 0))
			require(b.m.read(HANDLE+24) == first+sum(blocks))
		close(boards)
	for b in boards:
		require(b.disk.blocks[vol.first] == b.disk.blocks[vol.first+vol.width])
		data = b"".join(b.disk.blocks[first+i] for i in range(sum(blocks)+1))
		require(data[:len(payload)] == payload)
		require(b.served == [END]*len(b.served))
		require(sum(command == 12 for command, _ in b.card.commands) == 2)
		b.check()
	send(boards, b"M114\n")
	require(b"X:0.00 Y:0.00 Z:0.000" in boards[0].uart[-1])


def exercise(systems, volume, kind, dma_first):
	# A final partial sector goes through the file cache after two direct DMAs.
	length = 512*(volume.size+min(volume.size, 3))+73
	payload = Random(volume.clusters+kind).randbytes(length)
	first = mount(systems, volume, kind, dma_first)
	exchange(first, payload, True)
	second = mount(systems, volume, kind, dma_first, first)
	exchange(second, payload, False)
	for before, after in zip(first, second, strict=True):
		require(before.disk.blocks == after.disk.blocks and before.eeprom == after.eeprom)
		require([w[1:] for w in before.stops] == [r[1:] for r in after.stops])
		require(not any(t[0] for t in after.disk.transfers))
	return dict(resets=2, commands=2, probes=first[0].probes+second[0].probes,
		sdio=len(first[0].served)+len(second[0].served), stops=4, bytes_read=length, bytes_written=length)


def verify(sections, entries, raw=None, offsets=None):
	systems = list(models(sections, entries, raw, offsets))
	totals = Counter()
	for clusters, size, kind in ((1000, 2, 0), (5000, 4, 2), (90000, 4, 2)):
		for dma_first in (False, True):
			totals.update(exercise(systems, Volume(clusters, size, 2048), kind, dma_first))
	return dict(totals)
