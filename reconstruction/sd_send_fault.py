"""Faults in the linked SD-to-USART1 startup transfer with generated test data."""
from itertools import product
from random import Random

from machine import SP, require
from sd_blocks import WINDOW
from sd_card import ARG
from sd_reads import dma_value
from sd_uart_send import PREVIOUS, PacketCard, send, setup
from sd_uart_upload import reread
from transfer_packet import packet
from transfer_startup import SCREENS
from transfer_update import ATTEMPTS, ERROR, JOB, NUMBER, PHASE, SYNC, ack, begin_frame, data_frame

DATA = Random(0x4e160).randbytes(1547)
READS = ("first", "chain", "second", "tail")
CASES = ("short", "empty", "empty_error", "sync", "sync_error", "begin_id", "begin_length",
	"recover", "timeout", "wrong_size", *READS)


class FaultCard(PacketCard):
	def __init__(self, medium, fault):
		super().__init__(medium)
		self.fault = fault

	def transfer(self):
		disk = self.disk
		m = disk.m
		self.failure = "byte"
		if m.read(PHASE, 1) == 4 and not self.hits:
			buffer = dma_value(m, 0x50)
			if buffer == WINDOW:
				read = "chain"
			elif buffer == JOB+40:
				read = "tail"
			else:
				require(SP-4096 <= buffer < SP)
				read = "second" if m.read(JOB+8) else "first"
			if read == self.fault:
				self.failure = "persistent"
				self.sector = disk.reg(ARG) // (1 if disk.kind == 2 else 512)
		return super().transfer()


def exchange(image, fault):
	# A missing reply and an invalid reply take different return paths.
	# Nothing resets the previous error before the begin command.
	if fault in ("short", "empty", "empty_error"):
		return [], b"", int(fault == "empty_error"), 0
	if fault in ("sync", "sync_error"):
		return [b""]*3, SYNC*3, int(fault == "sync_error"), 0
	sent = SYNC+begin_frame(0x100000 if image == 2 else 0, len(DATA))
	if fault == "begin_id":
		return [ack(8), ack(3)], sent, 6, 0
	if fault == "begin_length":
		return [ack(8), packet(2, b"x")], sent, 3, 0
	replies = [ack(8), ack(2)]
	first = data_frame(0, DATA[:1024])
	if fault == "recover":
		return replies+[ack(2), b"?", ack(3), ack(3)], sent+first*3+data_frame(1, DATA[1024:]), 0, 2
	if fault == "timeout":
		return replies+[b""]*3, sent+first*3, 1, 1
	if fault == "wrong_size":
		return replies+[packet(3, b"x")]*3, sent+first*3, 3, 1
	if fault == "first":
		return replies, sent, 4, 1
	require(fault in ("chain", "second", "tail"))
	return replies+[ack(3)], sent+first, 4, 2


def check(pair, clusters, kind, image, fault):
	source_data = b"" if fault.startswith("empty") else DATA
	disk, source, dest = setup(pair, clusters, kind, image, source_data, 19 if fault == "short" else 20)
	pair.write(ERROR, int(fault.endswith("_error")), 1)
	media = [FaultCard(d, fault) for d in disk.media]
	answers, expected, error, count = exchange(image, fault)
	before = dict(disk.media[0].blocks)
	screens = disk.call(send, media, answers, expected)
	require(all(card.hits == int(fault in READS) for card in media))
	m = pair.original
	require(m.read(ERROR, 1) == error and m.read(NUMBER) == count)
	require(m.read(ATTEMPTS) == (3 if fault.startswith("sync") else 0))
	if fault in READS:
		require(m.read(JOB+8) == {"first": 0, "chain": 1024, "second": 1024, "tail": 1536}[fault])
	if fault == "short":
		require(not screens)
	else:
		require(screens == [("menu_clear",), ("dialog_screen", 4 if image == 2 else 3), ("menu_back",)])
	renamed = fault != "short" and not error
	require((before != disk.media[0].blocks) == renamed)
	reread(disk, source, None if renamed else source_data)
	reread(disk, dest, source_data if renamed else PREVIOUS)


def verify(pair):
	with pair.intercept(*SCREENS):
		for clusters, kind in product((1000, 5000, 90000), (0, 2)):
			for index, fault in enumerate(CASES):
				check(pair, clusters, kind, (index+kind+clusters) % 3, fault)
