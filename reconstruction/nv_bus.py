"""Compare EEPROM bit order, address selection, ACK timeouts and register activity."""
from machine import require
from settings import MIRROR

CONFIG, INPUT = 0x40010c00, 0x4221811c
CLOCK, OUTPUT = 0x42218198, 0x4221819c
BUF, DELAY = 0x20003003, MIRROR+0x800


def bits(value):
	return [(value >> i) & 1 for i in reversed(range(8))]


def written(pair, address):
	return [value for kind, a, size, value in pair.original.events if kind == "write" and a == address]


def test_bytes(pair):
	for value in range(256):
		pair.call("nv_send_byte", value)
		require(written(pair, OUTPUT) == bits(value))
		require(written(pair, CLOCK) == [0] + [1, 0]*8)
		for ack in (0, 1):
			pair.feed(INPUT, bits(value))
			require(pair.call("nv_receive_byte", ack, results=1) == value)
			require(written(pair, OUTPUT) == [1-ack])
			require(written(pair, CLOCK) == [0, 1]*9 + [0])
	# Any nonzero input sample is high. A nonzero acknowledge drives the line low.
	pair.feed(INPUT, [2, 0, 0, 0, 0, 0, 0, 0x80000000])
	require(pair.call("nv_receive_byte", 0x100, results=1) == 0x81)
	require(written(pair, OUTPUT) == [0])


def transaction(pair, read, offset, data, waits):
	incoming, outgoing = [], []
	for index, value in enumerate(data):
		address = (offset+index) & 0xffff
		outgoing += [1, 0]
		for step, byte in enumerate(((0xa0 + 2*(address >> 8)) & 255, address & 255, 0xa1 if read else value)):
			if read and step == 2:
				outgoing += [1, 0]
			outgoing += bits(byte) + [1]
			delay = waits[step]
			incoming += [1]*delay
			if delay == 251:
				outgoing += [0, 1]
			else:
				incoming.append(0)
		if read:
			incoming += bits(value)
			outgoing += [1]
		outgoing += [0, 1]
	pair.write(BUF-1, b"[" + (bytes(len(data)) if read else data) + b"]")
	pair.write(DELAY, 0x1234, 2)
	pair.feed(INPUT, incoming)
	pair.call("nv_read" if read else "nv_write", offset, BUF, len(data), limit=200000*(1+len(data)))
	require(pair.original.cpu.mem_read(BUF-1, len(data)+2) == b"[" + data + b"]")
	require(written(pair, OUTPUT) == outgoing, read, hex(offset), waits)
	require(pair.original.read(DELAY, 2) == (0xffff if data else 0x1234))
	if data:
		require(written(pair, CONFIG)[-1] == 0x3a55a55a)
	else:
		require(not pair.original.events)


def verify(pair):
	pair.reset()
	for m in pair.machines:
		m.cpu.mem_write(CONFIG, (0xba55a55a).to_bytes(4, "little"))
	test_bytes(pair)
	for read in (False, True):
		transaction(pair, read, 0, b"", [0]*3)
		for address in (0, 0xff, 0x1ff, 0x400, 0x6ff, 0x7ff, 0x7fff, 0xffff):
			transaction(pair, read, address, b"\x00\x81\xff", [0]*3)
		for step in range(3):
			for delay in (1, 249, 250, 251):
				waits = [0]*3
				waits[step] = delay
				transaction(pair, read, 0x345, b"\x5a", waits)
		transaction(pair, read, 0x123, b"\x96\x69", [251]*3)
	# Exercise the complete path from a G33 cell through both bus transfers.
	# The simulated readback differs from the stored word. It must not replace it.
	for cell in (0, 12, 24):
		pair.feed(INPUT, [0]*12 + ([0]*3 + bits(0xab))*4)
		value = 0x89abcd00 + cell
		pair.call("store_mesh_cell", value, cell, limit=1200000)
		require(pair.original.read(MIRROR+0x546+4*cell) == value)
