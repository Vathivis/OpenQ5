"""Round-trip files using the real FAT, disk and SD code on two sparse DMA cards."""
from itertools import product
from random import Random

from machine import require
from sd_blocks import VOLUME, LOCKS
from sd_files import FILE, DONE, POSITION, FLAGS, link
from sd_card import ARG, CMD, RESP, STATUS, INDEX, FIFO, LENGTH, BANK, ERROR, COMPLETE, reg
from sd_init import Card, command_list, nvic
from sd_mkdir import mkdir
from sd_open import SAMPLE, boot_volume, opened, read, close
from sd_power import OK
from sd_reads import DMA, TC, BUF, dma_value, dma_sectors
from sd_remove import unlink
from sd_rename import rename
from sd_streams import seek

FOLDER = b"1:/PARTS"
PATH = FOLDER+b"/Test model.gco"
MOVED = b"1:/FINAL.GCO"


class Register:
	"""A device responds on demand, with no pending scripted reads."""
	def __init__(self, read):
		self.popleft = read

	def __bool__(self):
		return False


class Disk:
	def __init__(self, m, kind, blocks, capacity):
		self.m = m
		self.kind = kind
		self.blocks = dict(blocks)
		self.capacity = capacity
		self.transfers = []
		self.fail = None

	def reg(self, address):
		offset = address-BANK
		return int.from_bytes(self.m.banks[BANK][offset:offset+4], "little")

	def index(self):
		return self.reg(CMD) & 63

	def transfer(self):
		m = self.m
		write = bool(dma_value(m, 0x44) & 16)
		count = dma_value(m, 0x48)//128
		buffer = dma_value(m, 0x50)
		sector = self.reg(ARG)
		if self.kind != 2:
			require(not sector % 512)
			sector //= 512
		require(0 < count <= self.capacity-sector, sector, count)
		require(self.index() == (24 if write else 17)+int(count > 1))
		require(self.reg(LENGTH) == 512*count and dma_value(m, 0x4c) == FIFO)
		require(dma_value(m, 0x44) & 1 and not buffer & 3)
		error = self.fail == (write, sector)
		self.transfers.append((write, sector, count, error))
		if not error:
			for i in range(count):
				if write:
					self.blocks[sector+i] = bytes(m.cpu.mem_read(buffer+512*i, 512))
				else:
					m.write(buffer+512*i, self.blocks.get(sector+i, bytes(512)))
		m.write(ERROR, 2 if error else 0, 1)
		m.write(COMPLETE, 1, 1)
		return TC


class Session:
	def __init__(self, pair, kind, clusters, size, partition, *, volume=VOLUME):
		pair.reset()
		nvic(pair)
		require(pair.call("volume_register", 1, volume, results=1) == 0)
		fat, blocks = boot_volume(clusters, size=size, partition=partition)
		*metadata, sector = sorted(blocks)
		card = Card(kind)
		card.identify()
		card.select()
		card.wide()
		dma_sectors(pair, card, blocks, metadata)
		require(opened(pair) == 0)
		require(command_list(pair.original.events) == card.commands)
		self.pair = pair
		self.first = partition+(32 if fat == 3 else 1)
		self.width = pair.original.read(volume+28)
		self.data = sector-(size if fat == 3 else 0)
		table = bytearray(512)
		for index in range(4 if fat == 3 else 3):
			link(table, fat, index, 0x0fffffff)
		blocks[self.first] = blocks[self.first+self.width] = bytes(table)
		self.media = [Disk(m, kind, blocks, self.data+clusters*size) for m in pair.machines]
		reg(pair, STATUS, OK)
		reg(pair, RESP, 0x900)
		self.call(read, SAMPLE, 64)
		self.call(close)

	def call(self, operation, *args, fail=None, **kwargs):
		for disk in self.media:
			disk.fail = fail
			disk.m.inputs[INDEX] = Register(disk.index)
			disk.m.inputs[DMA] = Register(disk.transfer)
		result = operation(self.pair, *args, **kwargs)
		a, b = self.media
		require(a.transfers == b.transfers and a.blocks == b.blocks)
		return result


def direct(pair, name, count, address=BUF):
	return pair.call(name, FILE, address, count, DONE, results=1, limit=2000000)


def session(pair, kind, clusters, size, partition):
	rng = Random(0x3b148+clusters)
	s = Session(pair, kind, clusters, size, partition)
	m = pair.original
	require(s.call(mkdir, FOLDER) == 0)
	require(s.call(opened, PATH, mode=7) == 0)
	content = bytearray(rng.randbytes(3*size*512+119))
	pair.write(BUF, bytes(content))
	require(s.call(direct, "file_write", len(content)) == 0)
	require(m.read(DONE) == len(content))
	s.call(seek, 507)
	delta = rng.randbytes(21)
	content[507:528] = delta
	pair.write(BUF, delta)
	require(s.call(direct, "file_write", len(delta)) == 0)
	s.call(close)
	require(not m.read(LOCKS))
	require(s.call(rename, PATH, MOVED[2:]) == 0)
	require(s.call(unlink, FOLDER) == 0)
	require(s.call(opened, MOVED) == 0)
	pair.write(BUF, bytes(len(content)))
	require(s.call(direct, "file_read", 0xffffffff) == 0)
	require(m.read(DONE) == m.read(POSITION) == len(content))
	require(m.cpu.mem_read(BUF, len(content)) == content)
	s.call(close)
	require(s.call(unlink, MOVED) == 0)
	require(s.call(opened, MOVED) == 4)
	disk = s.media[0]
	require(disk.blocks[s.first] == disk.blocks[s.first+s.width])
	require(any(t[0] and t[2] == size for t in disk.transfers))
	require(any(not t[0] and t[2] == size for t in disk.transfers))


def failures(pair):
	for kind, writing in product((0, 2), (False, True)):
		s = Session(pair, kind, 5000, 2, 0)
		require(s.call(opened, mode=3) == 0)
		pair.write(BUF, b"X"*1024)
		operation = "file_write" if writing else "file_read"
		require(s.call(direct, operation, 1024, fail=(writing, s.data)) == 1)
		m = pair.original
		require(m.read(FLAGS, 1) & 128 and m.read(DONE) == m.read(POSITION) == 0)
		require(s.call(direct, operation, 1024) == 2)
		require(s.media[0].blocks[s.data].startswith(SAMPLE))
		s.call(close)


def unaligned(pair):
	# A complete file operation exposes the same-sector behavior in both
	# directions. Distinct blocks detect either an advance or a repeated LBA.
	content = Random(0x3a7bc).randbytes(1024)
	for kind, skew, writing in product((0, 2), (1, 2, 3), (False, True)):
		s = Session(pair, kind, 5000, 2, 0)
		require(s.call(opened, mode=3) == 0)
		source = BUF+skew if writing else BUF
		pair.write(source, content)
		require(s.call(direct, "file_write", 1024, source) == 0)
		require(pair.original.read(DONE) == 1024)
		s.call(close)
		require(s.call(opened) == 0)
		target = BUF if writing else BUF+skew
		pair.write(target, b"\xfa"*1024)
		require(s.call(direct, "file_read", 1024, target) == 0)
		expected = content[512:]+bytes(512) if writing else content[:512]*2
		require(pair.original.read(DONE) == 1024)
		require(pair.original.cpu.mem_read(target, 1024) == expected)
		s.call(close)


def verify(pair):
	for args in product((0, 1, 2), (1000, 5000, 90000), (1, 2, 4), (0, 2048)):
		session(pair, *args)
	failures(pair)
	unaligned(pair)
