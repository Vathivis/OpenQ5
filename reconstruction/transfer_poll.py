"""Compare the transfer interrupt and poller using a synthetic serial stream."""
from itertools import product
from random import Random
from struct import pack

from machine import require
from sd_browser_start import mock_calls
from sd_card import reg
from sd_names import NAME_SERVICES
from sd_open import opened, read, close
from transfer_buffer import BASE, PORT, USART, frame, serial_ready
from transfer_packet import RX, HEAD, TAIL, queue
from transfer_receive import IDLE, RECEIVED, receive
from transfer_serial import clock_setup, port_value
from transfer_startup import ticks
from transfer_status import STATE
from transfer_update import wire
from transfer_upload import NAME, UPLOAD, RESULT, BYTES, FAILED, SCREENS, setup, start, chunk

DMA, CHANNEL, SET, CLEAR = 0x40020000, 0x40020058, 0x40011010, 0x40011014
HALF, COMPLETE = 0x40000, 0x20000
MODE, STORAGE, TABLE, FLAGS = 0x20002888, 0x200028b8, BASE+0x380, BASE+0x3c4
READER, WRITER, PHASE, LAST, NOW = BASE+0x3d4, BASE+0x3d5, STATE+1, BASE+0xb24, BASE+0xb28
UI = {"touch_map": 0, "gui_pump": 0}
POINTERS = pack("<16I", *(STORAGE+1024*i for i in range(16)))


def interrupts(pair, rng):
	pair.reset()
	m = pair.original
	for mask in (0, 0xefffffff, 0xffffffff, *(1 << i for i in range(32)), *[rng.getrandbits(32) for _ in range(32)]):
		pair.call("dma_clear", mask)
		require(m.events == [("write", DMA+4+(0x400 if mask & 0x10000000 else 0), 4, mask)])

	pair.write(TABLE, POINTERS)
	for half, full, phase, busy, failed, index in product((0, HALF), (0, COMPLETE), (0, 1, 2, 255),
			(0, 1, 255), (0, 1, 2), (0, 1, 7, 15)):
		body = rng.randbytes(1024)
		original = rng.randbytes(1024)
		target = STORAGE+index*1024
		pair.write(target, original)
		pair.write(RX, body)
		pair.write(WRITER, index, 1)
		pair.write(PHASE, phase, 1)
		pair.write(FAILED, failed, 1)
		pair.write(FLAGS+index, busy, 1)
		ctrl = rng.getrandbits(32)
		reg(pair, CHANNEL, ctrl)
		# Two separate samples allow completion during half-transfer service.
		pair.feed(DMA, [half | COMPLETE, full | HALF])
		pair.call("transfer_dma_irq")
		copied = bool(full and not busy)
		require(m.read(WRITER, 1) == (index+copied) % 16)
		require(m.read(PHASE, 1) == (phase if not full else 2 if busy else phase or 1))
		require(m.read(FLAGS+index, 1) == (1 if copied else busy))
		require(m.cpu.mem_read(target, 1024) == (body if copied else original))
		require(port_value(m, CHANNEL, 4) == ctrl | copied)
		pins = [event[1] for event in m.events if event[0] == "write" and event[1] in (SET, CLEAR)]
		require(pins == [SET]*(bool(half)+bool(full and busy))+[CLEAR]*int(copied and failed != 1))
		if copied:
			require(port_value(m, CHANNEL+4, 4) == 1024 and port_value(m, CHANNEL+12, 4) == RX)


def prepare(pair, kind=2, pump=None):
	setup(pair, kind, 2)
	clock_setup(pair)
	pair.call("serial_init")
	serial_ready(pair)
	mock_calls(pair, UI, {"gui_pump": pump or 0})
	return pair.original


def poll(pair):
	pair.call("transfer_poll", limit=4000000)
	m = pair.original
	ui = [event[0] for event in m.events if event[0] in UI]
	require(ui and ui == ["touch_map", "gui_pump"]*(len(ui)//2))
	require(m.events.count(("write", 0x40003000, 4, 0xaaaa)) == len(ui)//2)
	return len(ui)//2


def normal(pair):
	m = prepare(pair)
	for i, data in product((0, 5, 1019, 1023), (b"", b"?", b"q"*1023, frame(1, b"M997\n"))):
		queue(pair, data, i)
		require(poll(pair) == 1)
		require(m.read(TAIL) == m.read(HEAD) == (i+len(data)) % 1024)
		require(wire(m) == (IDLE if data.startswith(b"\xa5") else b""))
		require(any(e[0] == "write" and e[1] == CLEAR for e in m.events) == bool(data))

	cmd = frame(1, b"M997\n")
	for i in range(1, len(cmd)):
		queue(pair, cmd[:i], 1020)
		require(poll(pair) == 1 and not wire(m) and m.read(RECEIVED, 2) == i)
		queue(pair, cmd[i:])
		require(poll(pair) == 1 and wire(m) == IDLE and not m.read(RECEIVED, 2))

	for failed, elapsed, previous in product((0, 1, 2), (0, 1, 10499, 10500, 10501, 10502), (0, 0xfffffff8)):
		pair.write(FAILED, failed, 1)
		pair.write(FAILED+4, previous)
		now = (previous+elapsed) & 0xffffffff
		with ticks(pair, start=now):
			require(poll(pair) == 1)
		cleared = failed == 1 and elapsed-int(previous > now) > 10500
		require(m.read(FAILED, 1) == (0 if cleared else failed))
		require(any(e[0] == "write" and e[1] == CLEAR for e in m.events) == cleared)


def completed(pair, data):
	m = pair.original
	require(m.read(STATE, 1) == 14 and m.read(MODE) == 1)
	require(not m.read(UPLOAD) and m.read(PORT+24) == 115200)
	require(not port_value(m, USART+20) & 0x40)
	require([e for e in m.events if e[0] in SCREENS][-2:] == [("menu_clear",), ("dialog_screen", 5)])
	for timer in (0x40000000, 0x40000800, 0x40000c00):
		require(port_value(m, timer+12) & 1)
	if data is None:
		require(m.read(RESULT) == 2 and m.read(FAILED, 1) == 1)
		require(opened(pair, b"1:/"+NAME) == 4)
	else:
		require(m.read(RESULT) == 3 and not m.read(FAILED, 1) and m.read(BYTES) == len(data))
		require(opened(pair, b"1:/"+NAME) == 0)
		for i in range(0, len(data)+1, 2000):
			read(pair, data[i:i+2000], 2000)
		close(pair)


def packets(data, width):
	return [chunk(i, data[pos:pos+width], pos+width >= len(data)).ljust(1024, b"\0")
		for i, pos in enumerate(range(0, max(1, len(data)), width))]


def streams(pair, rng):
	# A complete header enters DMA mode from the ordinary serial queue.
	# At each UI callback supply the next completed DMA block when the
	# previous one is taken. Both machines have their own stream state.
	for kind, size, width in product((1, 2, 3), (0, 1, 512, 1024, 3465), (127, 512, 1015)):
		data = rng.randbytes(size)
		blocks = packets(data, width)
		delivered = {m: 0 for m in pair.machines}

		def pump(m):
			index = delivered[m]
			if m.read(STATE, 1) != 16 or m.read(PHASE, 1) == 2 or index == len(blocks):
				return 0
			if not index:
				require(m.read(PORT+24) == 1958400 and m.read(MODE) == 0)
				require(not m.read(TAIL, 8) and not m.read(LAST))
				require(m.cpu.mem_read(TABLE, 64) == POINTERS and not m.read(FLAGS, 18))
				require(not m.read(STORAGE, 16384))
				require(port_value(m, USART+20) & 0x40)
				require(port_value(m, CHANNEL, 4) == 0x3087)
				require(port_value(m, CHANNEL+4, 4) == 1024 and port_value(m, CHANNEL+8, 4) == USART+4)
			m.write(RX, blocks[index])
			m.write(PHASE, 2, 1)
			delivered[m] += 1
			return 0

		m = prepare(pair, kind, pump)
		pair.write(STORAGE, b"\xcc"*16384)
		pair.write(MODE, 1)
		pair.write(FLAGS, b"\xff"*18)
		pair.write(LAST, 0x410)
		queue(pair, start(NAME, size), 1019)
		with ticks(pair, start=0xfffffffb, step=250):
			require(poll(pair) == len(blocks)+2)
		require(m.read(READER, 1) == m.read(WRITER, 1) == len(blocks) % 16)
		require(not m.read(FLAGS, 16) and m.read(PHASE, 1) == 1)
		completed(pair, data)


def buffered(pair, rng):
	# Run the actual IRQ once per incoming block, then drain the queue.
	# The seventeenth block has to wait for the first free slot.
	for kind, count, index in product((1, 2, 3), (1, 2, 15, 16, 17), (0, 15)):
		m = prepare(pair, kind)
		data = rng.randbytes(521*count)
		with ticks(pair, start=0xfffffabc, step=100):
			receive(pair, start(NAME, len(data)))
			pair.write(TABLE, POINTERS)
			pair.write(READER, bytes([index, index]))
			for block in packets(data, 521):
				pair.write(RX, block)
				pair.feed(DMA, [HALF, COMPLETE])
				pair.call("transfer_dma_irq")
			require(m.read(PHASE, 1) == (2 if count == 17 else 1))
			require(poll(pair) == count)
		require(m.read(READER, 1) == m.read(WRITER, 1) == (index+count) % 16)
		require(not m.read(FLAGS, 16))
		completed(pair, data)


def failures(pair):
	m = prepare(pair)
	queue(pair, start(b"BAD?", 0))
	with ticks(pair):
		require(poll(pair) == 1 and m.read(FAILED, 1) == 1 and m.read(RESULT) == 2)
		require(not m.read(MODE) and not m.read(PORT+24))

	for gap, old, busy in product((4499, 4500, 4501, 4502), (123, 0xfffffff0), (False, True)):
		m = prepare(pair)
		with ticks(pair):
			receive(pair, start(NAME, 512))
		pair.write(LAST, old)
		if busy:
			pair.write(PHASE, 2, 1)
			pair.write(WRITER, 1, 1)
			pair.write(FLAGS+1, 1, 1)
		now = (old+gap) & 0xffffffff
		with ticks(pair, start=now, step=223):
			loops = poll(pair)
		require(loops == (2 if gap-int(old > now) <= 4500 else 1))
		require(m.read(NOW) == (now+223*(loops-1)) & 0xffffffff)
		completed(pair, None)

	for lost in (False, True):
		m = prepare(pair)
		with ticks(pair, step=500):
			receive(pair, start(NAME, 700))
			pair.write(TABLE, POINTERS)
			pair.write(FLAGS, bytes([1, int(not lost)]))
			pair.write(STORAGE, chunk(0, b"a"*600, False).ljust(1024, b"\0"))
			pair.write(STORAGE+1024, chunk(2, b"b"*100, True).ljust(1024, b"\0"))
			require(poll(pair) == (11 if lost else 2))
		completed(pair, None)


def verify(pair):
	interrupts(pair, Random(0x2c668))
	with pair.intercept(*NAME_SERVICES, *SCREENS, *UI):
		normal(pair)
		streams(pair, Random(0x2c1e8))
		buffered(pair, Random(0x2c218))
		failures(pair)
