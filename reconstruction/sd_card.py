"""Compare CSD and CID decoding and all combinations of SDIO transfer flags."""
from itertools import product
from random import Random
from struct import pack

from machine import require

STATE = 0x20001a48
INFO = 0x20004700
TYPE, MODE, STOP, ERROR, COMPLETE, RCA = (STATE+i for i in (0x78, 0x79, 0x7a, 0x7b, 0x7c, 0x80))
SDIO = 0x40018000
POWER, CLOCK, ARG, CMD, INDEX, RESP, RESP2, RESP3, RESP4 = range(SDIO, SDIO+36, 4)
TIMER, LENGTH, CONTROL, COUNT, STATUS, CLEAR, MASK = range(SDIO+36, SDIO+64, 4)
FIFO = SDIO+0x80
BANK = 0x40000000


def reg(pair, address, value):
	for m in pair.machines:
		m.banks[BANK][address-BANK:address-BANK+4] = pack("<I", value)


def decoded(pair):
	rng = Random(0x3a2d8)

	def check(kind, registers, dest):
		pair.write(STATE, rng.randbytes(136))
		pair.write(STATE+88, registers)
		pair.write(TYPE, kind, 1)
		pair.write(RCA, 0x1234fedc)
		if dest != STATE:
			pair.write(dest, rng.randbytes(96))
		saved = pair.original.read(STATE+72, 12)
		previous = pair.original.read(dest+72, 12)
		require(pair.call("sd_decode_info", dest, results=1) == 0)
		m = pair.original
		require(m.read(dest+84, 3) == kind*65536+0xfedc)
		if kind == 2:
			require(m.read(dest+80) == 512)
			require(m.read(dest+72, 8) == (m.read(dest+16)+1)*524288)
		elif kind in (0, 1, 3):
			block = 1 << m.read(dest+8, 1)
			require(m.read(dest+80) == block)
			require(m.read(dest+72, 8) == block*(m.read(dest+16)+1)*(4 << m.read(dest+24, 1)))
		else:
			require(m.read(dest+72, 12) == (saved if kind == 7 else previous))
		require(not m.events)

	for kind in range(256):
		check(kind, rng.randbytes(32), STATE if kind % 2 else INFO)
	for kind, dest in product((0, 1, 2, 3, 4, 7, 255), (STATE, INFO)):
		check(kind, bytes(32), dest)
		check(kind, b"\xff"*32, dest)
		for _ in range(10):
			check(kind, rng.randbytes(32), dest)
	for kind, bit in product((0, 2, 3, 7), range(256)):
		check(kind, (1 << bit).to_bytes(32, "little"), INFO)


def interrupts(pair):
	flags = ((256, 0), (2, 2), (8, 4), (32, 6), (16, 5), (512, 7))
	reg(pair, CMD, 0xb78effff)
	for value in range(1024):
		mask = 0x8765ffff ^ value
		reg(pair, STATUS, value)
		reg(pair, CLEAR, 0x8800)
		reg(pair, MASK, mask)
		pair.write(STOP, bytes((2 if value & 1 else 0, 39, 0)))
		pair.call("sdio_irq", masked=value & 1)
		m = pair.original
		for i, (flag, error) in enumerate(flags):
			if value & flag:
				require(m.read(ERROR, 2) == error+256*(flag == 256))
				require(m.events == [("read", STATUS, 4, value)]*(i+1)+[
					("read", CLEAR, 4, 0x8800), ("write", CLEAR, 4, 0x8800 | flag),
					("read", MASK, 4, mask), ("write", MASK, 4, mask & 0xffff3cc5)])
				break
		else:
			require(m.read(ERROR, 2) == 39)
			require(m.events == [("read", STATUS, 4, value)]*6)
	for i, (flag, error) in enumerate(flags[1:], 1):
		pair.feed(STATUS, [0]*i+[flag])
		pair.write(STOP, b"\1\xff\0")
		pair.call("sdio_irq")
		require(pair.original.read(ERROR, 2) == error)


def stop_command(pair):
	for ack, index, reply, delay in product((1, 4, 5, 64, 65, 68), (12, 0, 268), (0, 8, 0xffffffff), (0, 2)):
		for address, value in ((INDEX, index), (RESP, reply), (CMD, 0xaa00ffff), (MASK, 0xffffffff), (CLEAR, 0)):
			reg(pair, address, value)
		pair.feed(STATUS, [0x33a]+[0]*delay+[ack])
		pair.write(STOP, b"\1\xfe\0")
		pair.call("sdio_irq")
		error = 3 if ack & 4 else 1 if ack & 1 else 16 if index != 12 else reply & 8
		require(pair.original.read(ERROR, 2) == 256+error)
		writes = [(addr, v) for kind, addr, _, v in pair.original.events if kind == "write"]
		require(writes[:6] == [(ARG, 0)]+[(CMD, x) for x in (
			0xaa00f800, 0xaa00f80c, 0xaa00f84c, 0xaa00f84c, 0xaa00fc4c)])
		require(writes[-1] == (MASK, 0xffff3cc5))


def verify(pair):
	pair.reset()
	decoded(pair)
	interrupts(pair)
	stop_command(pair)
