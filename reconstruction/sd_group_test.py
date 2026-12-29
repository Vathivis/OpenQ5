"""Direct tests of the four SD entry points. No dispatcher or substituted firmware returns."""
from collections import Counter
import unicorn as uc

from eeprom_device import EEPROM
from machine import Machine, SRAM, require
from sd_blocks import LOCKS, VOLUME, VOLUMES
from sd_board_irq import Channel, InterruptBoard
from sd_board_mount import Volume
from sd_files import FILE, FLAGS, POSITION, link
from sd_init import Card, command_list
from sd_media import Register
from sd_position import ACTIVE, MOUNTED, RECORD
from sd_reads import DMA
from sd_scan import LINE, PENDING, SLOT

REQUESTS, STATUS, PATH = 0x200027e8, 0x20009a24, SRAM+0x4401
WRITING, TIMER = FILE+0x46e, 0x2000c82d
POLL, BEGIN, WRITE, END_RECORD = ("openq5_"+n for n in ("job_poll", "begin_record", "write_record", "end_record"))
REGS = [0x39580000+i for i in range(13)]
NAME = b"1:/GROUP.GCO"


class Direct(InterruptBoard):
	def __init__(self, sections, names, v, blocks=None):
		# Use only the shared MMIO driver and SDIO interrupt scheduler.
		self.entries, self.volume = names, v
		self.m = Machine(sections, {})
		self.u = self.m.cpu
		kind = 1 if v.fat == 1 else 2
		self.disk = Channel(self.m, kind, v.blocks if blocks is None else blocks, v.total)
		self.identification = Card(kind)
		self.identification.identify()
		self.identification.select()
		self.identification.wide()
		self.card = Card(kind)
		self.card.commands.clear()
		self.replies, self.starts, self.served = {}, [], []
		self.pending, self.suspended = False, None
		self.failure, self.fault = None, 2
		self.visits, self.results, self.original = Counter(), Counter(), False
		self.at(names["q5_sd_init"], self.identify)
		for key in (POLL, BEGIN, WRITE, END_RECORD, "q5_sdio_irq", "q5_file_open", "q5_file_close",
				"q5_file_write", "q5_nv_write", "q5_print_time_stop"):
			self.at(names[key], self.observe, key)
		self.u.hook_add(uc.UC_HOOK_BLOCK, self.schedule)
		# This isolated link has no startup. Provide the registered, unmounted
		# card pointer only. A successful descriptor must come from file_open.
		self.m.write(VOLUMES+4, VOLUME)
		self.m.write(PATH, NAME+b"\0")
		self.chip = EEPROM(self.m, bytearray(2048))

	def observe(self, u, pc, width, key):
		self.visits[key] += 1

	def run(self, key, *args):
		m = self.m
		require(not m.inputs and not self.card.commands and not m.handlers)
		for port in self.identification.ports:
			m.inputs[port] = Register(lambda p=port: self.answer(p))
		m.inputs[DMA] = Register(self.transfer)
		with self.chip.attach():
			result, = m.run(self.entries[key], args, REGS, 1, 10_000_000, 0)
		require(not any(self.replies.values()) and not self.suspended and not self.pending)
		require(command_list(m.events) == self.card.commands, key, command_list(m.events), self.card.commands)
		self.card.commands.clear()
		if self.served:
			self.check()
		self.results[key, result] += 1
		return result

	def line(self, text):
		require(len(text) <= 95)
		self.m.write(LINE, text.ljust(96, b"\0"))
		self.m.write(PENDING, 1, 1)
		return self.run(WRITE, FILE, SLOT)

	def poll(self, value):
		self.m.write(REQUESTS, value, 1)
		code = self.run(POLL, FILE)
		require(self.m.read(REQUESTS, 1) == value & 0xf8)
		return code

	def check_idle(self):
		require(not self.m.read(FILE) and not self.m.read(WRITING, 1))
		require(not self.m.read(LOCKS) and not self.m.read(LOCKS+12))

	def writer(self):
		require(self.m.read(FILE) == VOLUME and self.m.read(WRITING, 1) == 1)
		require(self.m.read(LOCKS) == VOLUME and self.m.read(LOCKS+10, 2) == 256)
		require(not self.m.read(LOCKS+12) and not self.m.read(FILE+ACTIVE, 1))


def full_card(v):
	# Leave just one unallocated data cluster after the existing Q5.CFG.
	blocks = dict(v.blocks)
	for i in range(v.width):
		blocks[v.first+i] = blocks[v.first+v.width+i] = bytes([255])*512
	fat = bytearray(blocks[v.first])
	link(fat, v.fat, 18 if v.fat == 3 else 3, 0)
	blocks[v.first] = blocks[v.first+v.width] = bytes(fat)
	if v.fat == 3:
		info = bytearray(blocks[1])
		info[488:492] = (1).to_bytes(4, "little")
		blocks[1] = bytes(info)
	return blocks


def inspect(b, expected):
	# Independent sector inspection. These fixtures fit one cluster.
	v, blocks = b.volume, b.disk.blocks
	require(0 < len(expected) <= 512 and blocks[v.root][:32] == v.blocks[v.root][:32])
	item = blocks[v.root][32:64]
	require(item[:11] == b"GROUP   GCO" and item[11] == 32)
	cluster = int.from_bytes(item[20:22], "little") << 16 | int.from_bytes(item[26:28], "little")
	require(cluster == (18 if v.fat == 3 else 3))
	require(int.from_bytes(item[28:], "little") == len(expected))
	sector = v.data+cluster-2
	require(blocks[sector][:len(expected)] == expected)
	require(all(blocks.get(v.first+i) == blocks.get(v.first+v.width+i) for i in range(v.width)))
	bits = (0, 12, 16, 32)[v.fat]
	offset = cluster*bits
	value = int.from_bytes(blocks[v.first][offset//8:offset//8+4], "little") >> (offset%8)
	mask = (1 << min(bits, 28))-1
	require(value & mask == mask)


def reopened(start, previous, expected):
	# Fresh CPU. Carry just the media. Exercise a reader with an independently
	# selected file and an active print state as the inputs to the poll.
	inspect(previous, expected)
	b = start(previous.disk.blocks)
	m = b.m
	require(b.run("q5_file_open", FILE, PATH, 1) == 0 and b.starts == [0])
	require(m.read(POSITION+4) == len(expected) and m.read(LOCKS+10, 2) == 1)
	m.write(FILE+MOUNTED, 1, 1)
	m.write(FILE+ACTIVE, 1, 1)
	m.write(STATUS, 1, 1)
	m.write(TIMER, 1, 1)
	m.write(RECORD, 0xa8, 1)
	b.chip.image[0x44c] = 0xa8
	m.write(FILE+0x940, FILE+0x8f4)
	before = len(b.served)
	require(b.run(BEGIN, FILE, PATH) == 0 and b.visits["q5_file_open"] == 1)
	for flags, state, active in ((0x80, 1, 1), (0x83, 2, 0), (0x82, 1, 1)):
		require(b.poll(flags) == 1 and m.read(STATUS, 1) == state and m.read(FILE+ACTIVE, 1) == active)
		require(m.read(FILE) == VOLUME and m.read(LOCKS+10, 2) == 1 and m.read(FILE+0x940) == FILE+0x8f4)
		require(m.read(TIMER, 1) and not b.chip.access)
	require(b.poll(0x87) == 1 and not m.read(STATUS, 1) and not m.read(FILE+ACTIVE, 1))
	require(not m.read(TIMER, 1) and m.read(RECORD, 1) == b.chip.image[0x44c] == 0xa9)
	require(b.chip.access == {("write", 0x44c): 1} and b.visits["q5_print_time_stop"] == 1)
	b.check_idle()
	m.write(STATUS, 2, 1)
	require(not b.poll(2) and m.read(STATUS, 1) == 2 and not m.read(FILE+ACTIVE, 1))
	require(len(b.served) == before and b.disk.blocks == previous.disk.blocks)


def upload(start, v, scenario):
	b = start(full_card(v) if scenario == "full" else None)
	m = b.m
	require(not b.run(BEGIN, 0, PATH) and not b.run(BEGIN, FILE, 0) and not b.served)
	if scenario == "open":
		b.failure = 0
		require(not b.run(BEGIN, FILE, PATH) and b.served == [2] and b.disk.blocks == v.blocks)
		b.check_idle()
	require(b.run(BEGIN, FILE, PATH) == 1 and m.read(VOLUME, 1) == v.fat)
	b.writer()
	require(not b.run(BEGIN, FILE, PATH) and not b.run(WRITE, FILE, SLOT))
	m.write(PENDING, 1, 1)
	require(not b.run(WRITE, FILE, SLOT+4) and not b.visits["q5_file_write"])
	lines = [b"A"*93]*5+[b"B"*34] if scenario == "full" else [b"M105", b"M114", b"C"*95]
	expected = b"".join(text+b"\n" for text in lines)
	for text in lines:
		require(b.line(text) == 1)
	require(m.read(POSITION) == m.read(POSITION+4) == len(expected))
	if scenario == "full":
		require(not b.line(b"D"*20) and m.read(POSITION) == m.read(POSITION+4) == 505)
		require(m.read(FLAGS, 1) & 0x80 and not b.line(b"M105") and b.visits["q5_file_write"] == 7)
		require(not b.run(END_RECORD, FILE))
	else:
		stop = scenario in ("stop", "stop_fault")
		failed = scenario in ("data", "root", "stop_fault")
		if failed:
			b.failure = len(b.served)+(4 if scenario != "data" else 0)
		if stop:
			m.write(TIMER, 1, 1)
			require(b.poll(7) == int(not failed) and not m.read(TIMER, 1))
			require(b.visits["q5_print_time_stop"] == 1)
		else:
			require(b.run(END_RECORD, FILE) == int(not failed))
		if failed:
			b.writer()
			target = m.read(FILE+24) if scenario == "data" else v.root
			require(b.disk.transfers[-1] == (True, target, 1, True) and b.served[-1] == 2)
			require(m.read(FLAGS, 1) & 0x80 and not b.line(b"M105"))
			require(not b.run(END_RECORD, FILE) and b.visits[END_RECORD] == 2)
			require(b.disk.transfers[b.failure+1] == (True, target, 1, False))
		elif stop:
			require(m.read(WRITING, 1) == 2 and not m.read(FILE) and not m.read(LOCKS))
			n = len(b.served)
			require(not b.line(b"M105") and not b.run(END_RECORD, FILE) and len(b.served) == n)
		else:
			require(b.visits[END_RECORD] == 1)
	b.check_idle()
	require(not b.run(END_RECORD, FILE))
	reopened(start, b, expected)


def verify(sections, names):
	names = {k: v & ~1 for k, v in names.items()}
	totals = Counter()
	for clusters in (1000, 7000, 70000):
		v = Volume(clusters, 1, 0)
		for scenario in ("clean", "open", "data", "root", "stop", "stop_fault", "full"):
			boards = []
			def start(blocks=None):
				b = Direct(sections, names, v, blocks)
				boards.append(b)
				return b

			try:
				upload(start, v, scenario)
			except Exception as exc:
				raise AssertionError(v.fat, scenario, boards[-1].disk.transfers[-7:]) from exc
			require(len(boards) == 2)
			for b in boards:
				b.check()
				totals.update(cpus=1, irqs=len(b.served), faults=b.served.count(2))
				for key in (POLL, BEGIN, WRITE, END_RECORD):
					for value in (0, 1):
						totals[key+"_"+str(value)] += b.results[key, value]
				totals["internal_end"] += b.visits[END_RECORD]-b.results[END_RECORD, 0]-b.results[END_RECORD, 1]
	require(totals["faults"] == 12 and totals["internal_end"] == 6 and all(n > 0 for n in totals.values()))
	return dict(totals)
