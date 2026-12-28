"""Restart from simulated PB6/PB7 EEPROM and SD sectors with or without stock flash."""
from collections import deque
from contextlib import contextmanager, ExitStack
from itertools import product
from struct import pack

import unicorn as uc

from machine import FLASH, require
from nv_bus import CLOCK, INPUT, OUTPUT, bits
from sd_blocks import LOCKS, VOLUME
from sd_cold_resume import PFT
from sd_files import FILE, POSITION
from sd_independent import Files, Independent
from sd_media import FOLDER, PATH as JOB, Register
from sd_mkdir import mkdir
from sd_open import opened
from sd_position import (ACTIVE, AXES, BED, CONFIG, CURRENT, FIRST, HEATERS, MOUNTED,
	OFFSET, RECORD, SECOND, floating, record)
from sd_reopen import MENU, SCREENS, SELECTED, STATUS
from sd_resume_file import HANDLE, SCALE, TOOL
from sd_scan import BUFFERED, HEAD, PENDING, SLOT
from settings import MIRROR
from transfer_buffer import PORT, frame, sent
from transfer_packet import TICKS
from transfer_serial import clock_setup
from uart import CONSOLE, USART1, USART3

BEGIN, END = 0x44c, 0x49b
HOME, MOVE, FAN = b"G28\n", b"G1 X11 Y-12 E1\n", b"M106 S73\n"
START, SEND, RECEIVE, STOP = [1, 0], [0]+[1, 0]*9, [0, 1]*9+[0], [0, 1]


class Chip:
	"""Decode each byte from PB7 writes and answer each ACK and read on PB7."""
	def __init__(self, m):
		self.m = m
		self.data = m.cpu.mem_read(MIRROR, 2048)
		self.reply = deque()

	def output(self):
		bus = [e[3] for e in self.m.events[self.cursor:] if e[:2] == ("write", OUTPUT)]
		self.cursor = len(self.m.events)
		return bus

	def sample(self):
		bus = self.output()
		if self.reply:
			require(not bus)
			return self.reply.popleft()
		require(len(bus) >= 9 and bus[-1] == 1, bus)
		value = sum(b << (7-i) for i, b in enumerate(bus[-9:-1]))
		prefix = bus[:-9]
		if self.phase == 0:
			require(prefix == self.stop+[1, 0] and 0xa0 <= value <= 0xae and not value & 1, prefix, value)
			self.address = (value-0xa0) << 7
			self.phase = 1
		elif self.phase == 1:
			require(not prefix)
			self.address += value
			require(BEGIN <= self.address < END)
			self.phase = 2
		else:
			if prefix:
				require(prefix == [1, 0] and value == 0xa1)
				self.reply.extend(bits(self.data[self.address]))
				self.reads.append(self.address)
				self.clocks.extend(START+SEND*2+START+SEND+RECEIVE+STOP)
				self.stop = [1, 0, 1]
			else:
				self.data[self.address] = value
				self.writes.append(self.address)
				self.clocks.extend(START+SEND*3+STOP)
				self.stop = [0, 1]
			self.phase = 0
		return 0

	def begin(self):
		self.cursor = self.phase = 0
		self.reads, self.writes, self.stop, self.clocks = [], [], [], []
		self.m.inputs[INPUT] = Register(self.sample)

	def finish(self, reads, writes):
		require(not self.reply and self.phase == 0 and self.output() == self.stop)
		require(self.reads == reads and self.writes == writes, self.reads, self.writes)
		require([e[3] for e in self.m.events if e[:2] == ("write", CLOCK)] == self.clocks)
		if reads or writes:
			require(self.m.read(MIRROR+0x800, 2) == 0xffff)
		require(self.m.cpu.mem_read(RECORD, END-BEGIN) == self.data[BEGIN:END])


def bus_call(fs, chips, name, *args, reads=(), writes=()):
	for chip in chips:
		chip.begin()
	fs.call(lambda pair: pair.call(name, *args, limit=9000000))
	for chip in chips:
		chip.finish(list(reads), list(writes))
		require(chip.data == chips[0].data)


@contextmanager
def screens(pair):
	# The saved-job screen is the only permitted UI destination here.
	def resume(m, *_):
		require(m.read(MENU+50, 1) == 0 and m.read(MENU, 1) == 3)
		m.events.append(("resume", m.read(POSITION), m.read(RECORD, 1), m.read(AXES+12)))

	with ExitStack() as stack:
		for m in pair.machines:
			stack.callback(m.cpu.ctl_flush_tb)
			for name in SCREENS:
				key = "q5_"+name
				pc = FLASH+pair.offsets[key] if m is pair.original else pair.entries[key]
				if name == "menu_06":
					m.handlers[key] = resume
					stack.callback(m.handlers.pop, key)
				hook = m.cpu.hook_add(uc.UC_HOOK_CODE, m.service, key, pc, pc)
				stack.callback(m.cpu.hook_del, hook)
			m.cpu.ctl_flush_tb()
		yield


def link(pair, buffered):
	clock_setup(pair)
	pair.call("serial_init")
	for port in (CONSOLE, PORT):
		pair.call("serial_start", port, 115200, 1)
	pair.write(USART1, 0x80)
	pair.write(USART3, 0x80)
	m = pair.machines[0]
	# The receiver chooses the second port after the sixth idle message.
	# Exercise the threshold before opening the job on either path.
	for i in range(1, 7 if buffered else 6):
		pair.write(TICKS, i*1001)
		pair.call("receive_commands")
		require(m.read(HEAD+9, 1) == i and m.read(BUFFERED, 1) == (i == 6))
		transmitted(m, False, [b"wait"])
	pair.write(FILE+MOUNTED, 1, 1)
	pair.write(HEATERS, pack("<II", FIRST, SECOND))
	pair.write(TOOL, FIRST)
	pair.write(SCALE, floating(80))
	pair.write(CONFIG+0x74, bytes((1, 1)))


def transmitted(m, buffered, lines):
	actual = sent(m, USART1 if buffered else USART3)
	require(not sent(m, USART3 if buffered else USART1))
	expected = b"".join(frame(2, line+b"\n") if buffered else line+b"\r\n" for line in lines)
	require(actual == expected, actual, expected)


def exercise(pair, clusters, kind, scan, buffered):
	fs = Files(pair, clusters, kind, 2, 2048)
	m = fs.m
	fs.start(0x67)
	require(fs.call(mkdir, FOLDER) == 0)
	offset = 507 if kind == 0 else 1019
	data = b"\n"*offset+HOME+MOVE+FAN
	require(fs.call(opened, JOB, 7) == 0)
	fs.write(data)
	fs.close()
	saved = offset+len(HOME)
	if scan:
		line = b"P:%d|T0:211.50|B:56.75|FanSp:140|h:14|m:59|Z:7.25|F:2700.00|C:0|" % saved
		require(fs.call(opened, PFT, 7) == 0)
		fs.write(line.ljust(100, b"\0"))
		fs.close()
	# Seed the path and offset from the independent job-selection state.
	record(pair, 0xa7, offset, path=JOB, tools=1, words=(0,)*7)
	chips = [Chip(device) for device in pair.machines]
	pair.write(STATUS, 2, 1)
	pair.write(CURRENT, pack("<fff", 8.5, 9.5, 10.5))
	pair.write(AXES+12, floating(3))
	changed = [*range(0x44d, 0x459), *range(0x465, 0x469)]
	bus_call(fs, chips, "save_resume_position", reads=changed, writes=changed)
	bus_call(fs, chips, "save_resume_position")

	fs.start(0xd4)
	link(pair, buffered)
	bus_call(fs, chips, "nv_read", BEGIN, RECORD, END-BEGIN, reads=range(BEGIN, END))
	require(m.cpu.mem_read(RECORD+1, 12) == pack("<fff", 8.5, 9.5, 10.5))
	require(m.read(RECORD+25) == floating(3))
	reads = [*range(0x470, 0x474), *range(0x461, 0x465)]
	writes = [*range(0x470, 0x474), 0x46c, 0x46d, 0x46b, 0x494, 0x496, 0x497, 0x49a,
		*range(0x461, 0x465), 0x469, 0x46a, 0x44c]
	bus_call(fs, chips, "load_resume_file", reads=reads if scan else (), writes=writes if scan else ())
	require(not m.read(HANDLE) and not m.read(LOCKS) and m.read(RECORD, 1) == (0xa8 if scan else 0xa7))
	with screens(pair):
		fs.call(lambda p: p.call("resume_reopen", FILE, limit=4000000))
	require(m.events[-1] == ("resume", saved if scan else offset, 0xa8 if scan else 0xa7, floating(1 if scan else 3)))
	require(m.string(SELECTED) == JOB and m.read(FILE) == VOLUME)
	transmitted(m, buffered, [b" Size:"+str(len(data)).encode(), b"File selected"])
	require(m.read(POSITION) == m.read(FILE+OFFSET) == (saved if scan else offset))
	require(m.read(CURRENT+8) == floating(7.25 if scan else 10.5))
	require(m.read(AXES+12) == floating(1 if scan else 3))
	require(m.read(FIRST+12) == floating(211 if scan else 202) and m.read(BED+12) == floating(56 if scan else 61))
	require(not m.read(PENDING, 1) and not m.read(FILE+ACTIVE, 1))
	# Read and consume commands to EOF. No physical motion is dispatched.
	pair.write(FILE+ACTIVE, 1, 1)
	for line in ((MOVE, FAN) if scan else (HOME, MOVE, FAN)):
		previous = m.read(POSITION)
		fs.call(lambda p: p.call("receive_commands", limit=2000000))
		require(m.read(POSITION) == previous+len(line) == m.read(FILE+OFFSET))
		require(m.read(PENDING, 1) == 1 and pair.call("peek_command", results=1) == SLOT)
		if line == FAN:
			require(m.read(SLOT+6, 2) == 106 and m.read(SLOT+32) == 73)
		else:
			require(m.read(SLOT+8, 2) == (1 if line == MOVE else 28))
		pair.call("finish_command", SLOT)
		require(not m.read(PENDING, 1))
	bus_call(fs, chips, "receive_commands", writes=[BEGIN])
	transmitted(m, buffered, [b"Done printing file", b"mks Done"])
	require(not m.read(FILE+ACTIVE, 1) and m.read(RECORD, 1) == 0xa9 and m.read(POSITION) == len(data))
	fs.close()
	fs.start(0xa6)
	bus_call(fs, chips, "nv_read", BEGIN, RECORD, END-BEGIN, reads=range(BEGIN, END))
	bus_call(fs, chips, "load_resume_file")
	require(m.read(RECORD, 1) == 0xa9 and fs.call(opened, PFT) == 4)
	require(fs.call(opened, JOB) == 0)
	fs.read(data)
	fs.close()


def verify(pair):
	for args in product((1000, 5000, 90000), (0, 2), (False, True), (False, True)):
		exercise(pair, *args)


def self_test(sections, entries):
	pair = Independent(sections, entries)
	verify(pair)
	return pair.count
