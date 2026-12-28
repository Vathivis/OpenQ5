"""Run one SD workflow with either one linked machine or the stock comparison pair."""
from itertools import product
from random import Random

from build import CODE
from machine import Machine, SRAM, require
from sd_blocks import LOCKS, VOLUME
from sd_card import INDEX, RESP, STATUS, reg
from sd_files import DONE, FILE, FLAGS, POSITION, link
from sd_list import INFO, NAME, destination, opendir, readdir
from sd_media import Disk, FOLDER, PATH as JOB, Register, direct
from sd_mkdir import mkdir
from sd_open import CFG, SAMPLE, SECOND, boot_volume, opened
from sd_power import OK
from sd_reads import BUF, DMA
from sd_receiver_retry import Media
from sd_remove import unlink
from sd_rename import rename
from sd_uart_upload import cards
from startup_test import constructor_boundary

PADDING = b"1:/Padding.bin"
MOVED = b"1:/Checked print.gcode"


class Independent:
	"""Load only compiled sections. The stock address space must be absent."""
	original = None

	def __init__(self, sections, entries):
		self.rewrite = Machine(sections, {})
		self.entries = entries
		self.machines = (self.rewrite,)
		self.write = self.rewrite.write
		self.feed = self.rewrite.feed
		self.count = 0
		require(all(lo >= CODE or hi < 0x08000000 for lo, hi, _ in self.rewrite.cpu.mem_regions()))

	def reset(self, ram):
		self.write(SRAM, ram)
		for bank in self.rewrite.banks.values():
			bank[:] = bytes(len(bank))

	def call(self, name, *args, results=0, limit=200000):
		regs = [0x94600000+i*0x41+(self.count & 63) for i in range(13)]
		ret = self.rewrite.run(self.entries["q5_"+name], args, regs, results, limit, 0)
		self.count += 1
		return ret[0] if results == 1 else ret


def initialize(pair, fill):
	pair.reset(bytes([fill])*65536)
	if pair.original is None:
		pair.call("load_runtime", 0, limit=600000)
	else:
		with constructor_boundary(pair, extra_frame=8) as hits:
			pair.call("load_runtime", 0, limit=600000)
			require(hits == [0x730f0, 0x730f4, 0x730f8])
	m = pair.machines[0]
	require(not m.read(FILE) and not m.read(VOLUME) and not m.read(LOCKS))
	require(m.string(0x20001ce0) == b"1:/mks_pft.sys")
	require(pair.call("volume_register", 1, VOLUME, results=1) == 0)
	reg(pair, STATUS, OK)
	reg(pair, RESP, 0x900)


class Files:
	def __init__(self, pair, clusters, kind, size, partition):
		self.pair = pair
		self.m = pair.machines[0]
		self.size = size
		self.fat, blocks = boot_volume(clusters, size=size, partition=partition)
		self.first = partition+(32 if self.fat == 3 else 1)
		self.data = max(blocks)-(size if self.fat == 3 else 0)
		self.width = (self.data-self.first-(0 if self.fat == 3 else 2))//2
		self.initial = bytearray(512)
		for index in range(4 if self.fat == 3 else 3):
			link(self.initial, self.fat, index, 0x0fffffff)
		blocks[self.first] = blocks[self.first+self.width] = bytes(self.initial)
		self.disks = [Disk(m, kind, blocks, self.data+clusters*size) for m in pair.machines]

	def compare(self):
		ref = self.disks[0]
		for disk in self.disks[1:]:
			require(disk.transfers == ref.transfers and disk.blocks == ref.blocks)

	def start(self, fill):
		initialize(self.pair, fill)
		with cards(self.pair, [Media(disk, "byte", None) for disk in self.disks]):
			require(opened(self.pair, CFG) == 0)
		self.compare()
		require(self.m.read(VOLUME, 1) == self.fat and self.m.read(VOLUME+2, 1) == self.size)
		require(self.m.read(VOLUME+28) == self.width and self.m.read(VOLUME+44) == self.data)
		self.read(SAMPLE)
		self.close()

	def call(self, operation, *args, fail=None, **kwargs):
		for disk in self.disks:
			disk.fail = fail
			disk.m.inputs[INDEX] = Register(disk.index)
			disk.m.inputs[DMA] = Register(disk.transfer)
		result = operation(self.pair, *args, **kwargs)
		self.compare()
		return result

	def status(self, name, *args):
		return self.call(lambda p: p.call(name, *args, results=1, limit=2000000))

	def close(self, handle=FILE):
		require(self.status("file_close", handle) == 0 and not self.m.read(handle))

	def write(self, data, handle=FILE):
		self.pair.write(BUF, bytes(data))
		require(self.status("file_write", handle, BUF, len(data), DONE) == 0)
		require(self.m.read(DONE) == len(data))

	def read(self, expected):
		self.pair.write(BUF, b"\xcd"*(len(expected)+1))
		require(self.call(direct, "file_read", len(expected) or 1) == 0)
		require(self.m.read(DONE) == len(expected))
		require(self.m.cpu.mem_read(BUF, len(expected)+1) == bytes(expected)+b"\xcd")


def exercise(pair, clusters, kind, size, partition):
	fs = Files(pair, clusters, kind, size, partition)
	m = fs.m
	fs.start(0x5a)
	require(fs.call(mkdir, FOLDER) == 0)
	require(fs.call(opened, JOB, 7) == 0)
	stride = size*512
	data = bytearray(Random(0x0b938+clusters+size).randbytes(3*stride+97))
	fs.write(data[:stride])
	first = m.read(FILE+16)
	# Occupy the next cluster with another file before extending the first.
	require(fs.call(opened, PADDING, 7, SECOND) == 0)
	fs.write(b"!"*stride, SECOND)
	require(m.read(SECOND+16) == first+1)
	fs.close(SECOND)
	fs.write(data[stride:])
	following = fs.status("fat_get", VOLUME, first)
	require(following == first+2)
	require(fs.status("file_seek", FILE, stride-3) == 0)
	data[stride-3:stride+6] = b"G1 X8 E4\n"
	fs.write(data[stride-3:stride+6])
	require(fs.status("file_sync", FILE) == 0 and m.read(POSITION) == stride+6)
	require(fs.call(opened, JOB, 1, SECOND) == 16)
	require(fs.call(unlink, JOB) == 16)

	# Lose the open handle and live RAM. Keep the two separate sector stores.
	fs.start(0x96)
	require(fs.call(opendir, FOLDER) == 0)
	destination(pair)
	require(fs.call(readdir) == 0 and m.read(INFO) == len(data))
	require(m.string(NAME) == JOB[len(FOLDER)+1:] and m.read(INFO+8, 1) == 0x20)
	require(fs.call(readdir) == 0 and not m.string(INFO+9))
	require(fs.call(readdir, 0) == 0 and fs.call(readdir) == 0 and m.read(INFO) == len(data))
	require(fs.call(opened, JOB) == 0)
	fs.read(data)
	fs.read(b"")
	require(m.read(POSITION) == len(data))
	require(fs.status("file_seek", FILE, stride-3) == 0)
	fs.read(data[stride-3:stride+6])
	require(fs.status("file_seek", FILE, 0) == 0)
	bad = fs.data+(following-2)*size
	pair.write(BUF, bytes(stride))
	require(fs.call(direct, "file_read", len(data), fail=(False, bad)) == 1)
	require(m.read(DONE) == m.read(POSITION) == stride and m.read(FLAGS, 1) & 0x80)
	require(m.cpu.mem_read(BUF, stride) == data[:stride])
	require(fs.call(direct, "file_read", 1) == 2 and not m.read(DONE))
	fs.close()
	require(fs.call(rename, JOB, MOVED[2:]) == 0)
	require(fs.call(unlink, FOLDER) == 0 and fs.call(unlink, PADDING) == 0)
	fs.start(0xbc)
	require(fs.call(opened, JOB) == 5 and fs.call(opened, MOVED) == 0)
	fs.read(data)
	fs.close()
	require(fs.call(unlink, MOVED) == 0 and not m.read(LOCKS))
	fs.start(0x3e)
	require(fs.call(opened, MOVED) == 4 and fs.call(opened, PADDING) == 4)
	for disk in fs.disks:
		require(disk.blocks[fs.first] == disk.blocks[fs.first+fs.width] == fs.initial)
		require([t for t in disk.transfers if t[-1]] == [(False, bad, size, True)])
		require(any(write and count == size for write, _, count, _ in disk.transfers))


def verify(pair):
	for args in product((1000, 5000, 90000), (0, 2), (1, 2), (0, 2048)):
		exercise(pair, *args)


def self_test(sections, entries):
	pair = Independent(sections, entries)
	verify(pair)
	return pair.count
