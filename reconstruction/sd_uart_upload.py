"""Receive an upload through USART1 and DMA1, then remount and read every byte."""
from contextlib import contextmanager
from itertools import product
from random import Random

import unicorn as uc
from unicorn import arm_const as arm

from machine import FLASH, require
from sd_blocks import LOCKS, VOLUME
from sd_browser_start import mock_calls
from sd_card import reg
from sd_files import DONE, FILE, POSITION
from sd_init import command_list
from sd_media import FOLDER, PATH as JOB, Session, direct
from sd_mkdir import mkdir
from sd_open import close, opened, read
from sd_reads import BUF
from sd_receiver_retry import Media
from sd_resume_link import write_file
from sd_streams import seek
from transfer_buffer import PORT, USART, frame, serial_ready
from transfer_packet import HEAD, RX, TAIL
from transfer_poll import (CHANNEL, COMPLETE, DMA, FLAGS, HALF, MODE, PHASE, POINTERS,
	READER, SET, STORAGE, TABLE, WRITER, packets, poll)
from transfer_receive import IDLE, RECEIVED
from transfer_serial import clock_setup, port_value
from transfer_startup import ticks
from transfer_status import STATE
from transfer_update import wire
from transfer_upload import BYTES, FAILED, NAME, PATH, RESULT, SCREENS, SIZE, UPLOAD, start

UI = dict(SCREENS, touch_map=0)


def prepare(pair, clusters, kind, size=2):
	disk = Session(pair, kind, clusters, size, 2048)
	clock_setup(pair)
	pair.call("serial_init")
	pair.call("serial_start", PORT, 115200, 1)
	serial_ready(pair)
	pair.write(MODE, 1)
	mock_calls(pair, UI, {})
	return disk


def interrupt(pair, data):
	# A fresh status sample for the three error tests and the pending bit.
	m = pair.original
	cursor = m.read(HEAD)
	require(len(data) <= (m.read(TAIL)-cursor-1) % 1024)
	for byte in data:
		pair.feed(USART, [0xa0]*4)
		pair.feed(USART+4, [byte])
		pair.call("usart1_irq")
		require(m.read(RX+cursor, 1) == byte)
		cursor = (cursor+1) % 1024
		require(m.read(HEAD) == cursor and ("write", SET, 4, 0x80) in m.events)
	reg(pair, USART, 0x80)


@contextmanager
def cards(pair, media, count=1):
	hooks = []
	try:
		for card in media:
			hooks.append((card.disk.m.cpu, card.attach(pair)))
			card.disk.m.cpu.ctl_flush_tb()
		yield
	finally:
		for cpu, hook in hooks:
			cpu.hook_del(hook)
			cpu.ctl_flush_tb()
	for card in media:
		require(card.starts == count and not any(card.replies.values()))
		cmds = command_list(e for e in card.disk.m.events if len(e) == 4)
		sequence = card.card.commands
		require(sum(cmds[i:i+len(sequence)] == sequence for i in range(len(cmds))) == count)


def readers(disk):
	return [Media(medium, "byte", None) for medium in disk.media]


@contextmanager
def schedule(pair, blocks):
	"""Use each GUI service point to run one actual channel 5 handler."""
	hooks = []
	delivered = {m: 0 for m in pair.machines}

	def pump(cpu, pc, width, arg):
		m, irq = arg
		m.events.append(("gui_pump",))
		n = delivered[m]
		if m.read(STATE, 1) != 16 or n == len(blocks):
			cpu.reg_write(arm.UC_ARM_REG_PC, cpu.reg_read(arm.UC_ARM_REG_LR))
			return
		require(m.read(PORT+24) == 1958400 and m.read(MODE) == 0)
		require(port_value(m, USART+20) & 0x40)
		require(port_value(m, CHANNEL, 4) == 0x3087)
		require(port_value(m, CHANNEL+4, 4) == 1024 and port_value(m, CHANNEL+8, 4) == USART+4)
		require(port_value(m, CHANNEL+12, 4) == RX and m.cpu.mem_read(TABLE, 64) == POINTERS)
		require(m.read(READER, 1) == m.read(WRITER, 1) == n % 16)
		require(not m.read(FLAGS, 16) and not m.read(TAIL, 8))
		if not n:
			require(not m.read(STORAGE, 16384))
		m.write(RX, blocks[n])
		m.feed(DMA, [HALF, COMPLETE])
		delivered[m] += 1
		# Tail-call the mapped IRQ. It returns with the UI call's own LR.
		cpu.reg_write(arm.UC_ARM_REG_PC, irq | 1)

	try:
		for m in pair.machines:
			def address(key):
				return FLASH+pair.offsets[key] if m is pair.original else pair.entries[key]

			pc = address("q5_gui_pump")
			irq = address("q5_transfer_dma_irq")
			hooks.append((m.cpu, m.cpu.hook_add(uc.UC_HOOK_CODE, pump, (m, irq), pc, pc)))
			m.cpu.ctl_flush_tb()
		yield delivered
	finally:
		for cpu, hook in hooks:
			cpu.hook_del(hook)
			cpu.ctl_flush_tb()
	require(delivered[pair.original] == delivered[pair.rewrite])


def foreground(pair, media, blocks, starts=1):
	with cards(pair, media, starts), schedule(pair, blocks) as delivered:
		with ticks(pair, start=0xfffffffb, step=250):
			loops = poll(pair)
	return loops, delivered[pair.original]


def ordinary(pair, data, reply=b""):
	interrupt(pair, data)
	with schedule(pair, []):
		require(poll(pair) == 1)
	m = pair.original
	require(m.read(HEAD) == m.read(TAIL) and wire(m) == reply)


def remount(pair, disk, path):
	with cards(pair, readers(disk)):
		return opened(pair, path)


def reread(disk, path, data):
	pair = disk.pair
	require(pair.call("volume_register", 1, VOLUME, results=1) == 0)
	result = disk.call(remount, disk, path)
	require(result == (4 if data is None else 0))
	if data is not None:
		m = pair.original
		if len(data) >= 1024:
			# The unaligned stock reader repeats the first LBA of a
			# multi-sector request. Verify this separately from the file.
			disk.call(read, data[:512]*2, 1024)
			disk.call(seek, 0)
		require(disk.call(direct, "file_read", len(data)+1) == 0)
		require(m.read(DONE) == m.read(POSITION) == len(data))
		require(m.cpu.mem_read(BUF, len(data)) == data)
		disk.call(close)
	require(not pair.original.read(LOCKS))


def check(pair, clusters, kind, path, data, width):
	disk = prepare(pair, clusters, kind)
	m = pair.original
	if path == JOB:
		require(disk.call(mkdir, FOLDER) == 0)
		write_file(disk, path, b"old"*503, True)
		require(disk.call(opened, path) == 0)
	pair.write(STORAGE, b"\xcc"*16384)
	pair.write(TAIL, 1019)
	pair.write(HEAD, 1019)
	header = start(path[3:], len(data))
	edge = 1+len(data) % (len(header)-1)
	ordinary(pair, header[:edge])
	require(m.read(RECEIVED, 2) == edge)
	interrupt(pair, header[edge:])
	blocks = packets(data, width)
	before = len(disk.media[0].transfers)
	loops, count = disk.call(foreground, readers(disk), blocks)
	require(count == len(blocks) and loops == count+1)
	require(m.read(STATE, 1) == 14 and m.read(MODE) == 1 and not m.read(FAILED, 1))
	require(m.read(RESULT) == 3 and m.read(BYTES) == m.read(SIZE) == len(data))
	require(m.read(PORT+24) == 115200 and not port_value(m, USART+20) & 0x40)
	require(m.string(PATH) == path and not m.read(UPLOAD) and not m.read(FILE) and not m.read(LOCKS))
	require(m.read(READER, 1) == m.read(WRITER, 1) == count % 16)
	require(not m.read(FLAGS, 16) and m.read(PHASE, 1) == 1)
	require([e for e in m.events if e[0] in SCREENS] == [("menu_clear",), ("dialog_screen", 5)]*2)
	writes = [t for t in disk.media[0].transfers[before:] if t[0]]
	require(writes and all(not t[-1] for t in writes))
	ordinary(pair, frame(1, b"M997\n"), IDLE)
	reread(disk, path, data)


def verify(pair):
	rng = Random(0x2c668)
	with pair.intercept(*UI):
		for clusters, kind, path in product((1000, 5000, 90000), (0, 2), (b"1:/"+NAME, JOB)):
			for length, width in ((0, 512), (1, 512), (511, 127), (512, 512), (513, 512),
					(1015, 1015), (1024, 1015), (3465, 200)):
				check(pair, clusters, kind, path, rng.randbytes(length), width)
