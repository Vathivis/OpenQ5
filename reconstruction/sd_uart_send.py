"""Read synthetic files from SD sectors and exchange packets through USART1."""
from collections import deque
from contextlib import contextmanager
from itertools import product
from random import Random

import unicorn as uc
from unicorn import arm_const as arm

from machine import FLASH, REGS, SP, require
from sd_blocks import LOCKS, VOLUME
from sd_browser_start import mock_calls
from sd_reads import DMA, dma_value
from sd_receiver_retry import Media
from sd_resume_link import write_file
from sd_uart_upload import cards, interrupt, prepare, reread
from transfer_buffer import PORT, USART
from transfer_packet import HEAD, RX, TAIL, TICKS
from transfer_serial import port_value
from transfer_startup import CURRENT, NAMES, SCREENS, exchange, ticks
from transfer_update import ERROR, JOB, NUMBER, OFFSET, PHASE, SIZE, wire

FRAME = (*REGS[:4], REGS[12], arm.UC_ARM_REG_LR, arm.UC_ARM_REG_XPSR)
PRESERVED = (*REGS[4:12], arm.UC_ARM_REG_SP, arm.UC_ARM_REG_PRIMASK)
PREVIOUS = b"previous file"*57


class PacketCard(Media):
	"""Keep private stack addresses out of the peripheral event comparison."""
	def __init__(self, medium):
		super().__init__(medium, "byte", None)
		self.packets = []

	def transfer(self):
		m = self.disk.m
		ptr = dma_value(m, 0x50)
		# The linker can change the packet's stack offset. Check the real
		# target and keep the offset in the outgoing file in the trace.
		if SP-4096 <= ptr < SP:
			count = dma_value(m, 0x48)//128
			require(not dma_value(m, 0x44) & 16 and m.read(PHASE, 1) == 4)
			require(not ptr % 4 and m.cpu.reg_read(arm.UC_ARM_REG_SP) <= ptr <= SP-count*512)
			pos = m.read(JOB+8)
			require(count in (1, 2) and pos+512*count <= m.read(SIZE))
			entry = ("write", DMA+0x50, 4, ptr)
			i = len(m.events)-1
			while i >= 0 and m.events[i][:2] != entry[:2]:
				i -= 1
			require(i >= 0 and m.events[i] == entry)
			m.events[i] = ("write", DMA+0x50, 4, ("packet", pos, count))
			self.packets.append((pos, count))
		return super().transfer()


class SerialPeer:
	"""Schedule the real USART1 ISR between clock samples, one byte at a time."""
	def __init__(self, m, irq, answers):
		self.m = m
		self.irq = irq
		self.answers = answers
		self.cursor = self.ends = self.received = 0
		self.time = 0xfffffff8
		self.pending = deque()
		self.frame = None

	def sample(self, cpu, pc, width, user):
		m = self.m
		if self.frame is not None:
			frame, kept, head, byte = self.frame
			require(tuple(cpu.reg_read(r) for r in PRESERVED) == kept)
			require(m.read(HEAD) == (head+1) % 1024 and m.read(RX+head, 1) == byte)
			for register in (USART, USART+4):
				require(not m.inputs[register])
				del m.inputs[register]
			for reg, value in zip(FRAME, frame):
				cpu.reg_write(reg, value)
			self.frame = None
			self.received += 1
			return

		for e in m.events[self.cursor:]:
			if e == ("write", USART+4, 2, 0xc0):
				self.ends += 1
				if not self.ends % 2:
					index = self.ends//2-1
					require(not self.pending and index < len(self.answers))
					self.pending.extend(self.answers[index])
		self.cursor = len(m.events)
		m.write(TICKS, self.time)
		m.events.append(("time", TICKS, 4, self.time))
		self.time = (self.time+5) & 0xffffffff
		if self.pending:
			byte = self.pending.popleft()
			self.frame = (tuple(cpu.reg_read(r) for r in FRAME), tuple(cpu.reg_read(r) for r in PRESERVED),
				m.read(HEAD), byte)
			require(port_value(m, USART+12) & 0x20)
			m.feed(USART, [0xa0]*4)
			m.feed(USART+4, [byte])
			cpu.reg_write(arm.UC_ARM_REG_LR, pc | 1)
			cpu.reg_write(arm.UC_ARM_REG_PC, self.irq | 1)


@contextmanager
def replies(pair, answers):
	peers, hooks = [], []
	try:
		for m in pair.machines:
			def address(key):
				return FLASH+pair.offsets[key] if m is pair.original else pair.entries[key]

			pc = address("q5_millis")
			peer = SerialPeer(m, address("q5_usart1_irq"), answers)
			peers.append(peer)
			hooks.append((m.cpu, m.cpu.hook_add(uc.UC_HOOK_CODE, peer.sample, None, pc, pc)))
			m.cpu.ctl_flush_tb()
		yield
	finally:
		for cpu, hook in hooks:
			cpu.hook_del(hook)
			cpu.ctl_flush_tb()
	for peer in peers:
		require(not peer.pending and peer.frame is None and peer.ends == 2*len(answers))
		require(peer.received == sum(map(len, answers)))


def send(pair, media, answers, expected):
	with cards(pair, media), ticks(pair), replies(pair, answers):
		pair.call("wifi_startup", limit=6000000)
	m = pair.original
	require(wire(m) == expected)
	require(not m.read(PHASE, 1) and not m.read(LOCKS) and not m.read(JOB))
	require(media[0].packets == media[1].packets)
	return [e for e in m.events if e[0] in SCREENS]


def setup(pair, clusters, kind, image, data, ready=20):
	disk = prepare(pair, clusters, kind)
	mock_calls(pair, SCREENS, {})
	source = b"1:/"+NAMES[image].encode()
	dest = b"1:/"+CURRENT[image].encode()
	write_file(disk, dest, PREVIOUS, True)
	write_file(disk, source, data, True)
	require(pair.call("volume_register", 1, VOLUME, results=1) == 0)
	pair.write(TAIL, 995)
	pair.write(HEAD, 995)
	interrupt(pair, b"Q"*ready)
	return disk, source, dest


def check(pair, clusters, kind, image, data):
	disk, source, dest = setup(pair, clusters, kind, image, data)
	media = [PacketCard(d) for d in disk.media]
	screens = disk.call(send, media, *exchange(image, data))
	m = pair.original
	require(screens == [("menu_clear",), ("dialog_screen", 4 if image == 2 else 3), ("menu_back",)])
	require(m.read(PORT+24) == 115200 and m.read(HEAD) == m.read(TAIL))
	require(not m.read(ERROR, 1) and m.read(SIZE) == len(data))
	require(m.read(OFFSET) == (0x100000 if image == 2 else 0))
	require(m.read(NUMBER) == (len(data)+1023)//1024)
	require(media[0].packets == [(i, min(2, (len(data)-i)//512)) for i in range(0, len(data)-511, 1024)])
	reread(disk, source, None)
	reread(disk, dest, data)


def verify(pair):
	rng = Random(0x4e584)
	with pair.intercept(*SCREENS):
		for clusters, kind, image, length in product((1000, 5000, 90000), (0, 2), range(3), (1, 512, 1024, 2501)):
			data = rng.randbytes(length)
			check(pair, clusters, kind, image, data)
