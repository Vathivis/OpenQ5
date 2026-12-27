"""Verify the writer ABI, short writes and integer formatting."""
from contextlib import contextmanager
from itertools import product
from random import Random
from struct import pack

import unicorn as uc

from machine import FLASH, REGS, require
from numeric_arithmetic import MASK, SIGN

FIELD, BUFFER, CURSOR, TEXT, DEST = 0x20005000, 0x20005100, 0x20005200, 0x20005300, 0x20006000
WRITER = FLASH+0x2256f
LEFT, ALT, ZERO = 4, 8, 16


def init(pair, word=0, prefix=0, precision=-1, width=0, flags=0, leading=0, body=None, length=0):
	pointer = BUFFER+prefix if body is None else body
	data = pack("<QIIIiiiiiiIiiHB", word & MASK, CURSOR, pointer, BUFFER, prefix, 0, 0, leading, 0, 0,
		0, precision, width, flags, length)
	pair.write(FIELD, data+b"\xcc"*5)
	pair.write(BUFFER-1, b"\x7e"*128)
	pair.write(CURSOR, DEST)


def segment(m, addr, size):
	return bytes(m.cpu.mem_read(addr, size)) if size else b""


def rendered(m):
	p = m.read(FIELD+12)
	body, suffix, lead, middle, trail = [m.read(FIELD+offset) for offset in range(24, 44, 4)]
	require(max(body, suffix, lead, middle, trail) < 4096)
	return (b"0"*lead+segment(m, p, body)+b"0"*middle+segment(m, p+body, suffix)+b"0"*trail)


@contextmanager
def writer_pointer(pair, name):
	# A callback argument must identify the corresponding implementation
	# in each independent executable. No application memory is shared.
	def translate(cpu, pc, size, data):
		require(cpu.reg_read(REGS[0]) == WRITER)
		cpu.reg_write(REGS[0], pair.entries["q5_format_put"] | 1)

	pc = pair.entries["q5_"+name]
	cpu = pair.rewrite.cpu
	hook = cpu.hook_add(uc.UC_HOOK_CODE, translate, None, pc, pc)
	try:
		yield
	finally:
		cpu.hook_del(hook)


def search(pair):
	for data in (b"", b"\xff", b"01234x5x", bytes(range(1, 256))*2):
		pair.write(TEXT, data+b"\0")
		for ch in (*range(256), -1, 0x100, 0x178):
			i = (data+b"\0").find(bytes([ch & 255]))
			actual = pair.call("string_first", TEXT, ch, results=1)
			require(actual == (0 if i < 0 else TEXT+i))


def put(pair):
	pair.write(CURSOR, DEST)
	for i, value in enumerate((*range(256), -1, 0x1234, 0x80000041)):
		require(pair.call("format_put", CURSOR, value, results=1) == CURSOR)
		require(pair.original.read(CURSOR) == DEST+i+1 and pair.original.read(DEST+i, 1) == value & 255)


def send(pair, rng):
	payload = rng.randbytes(320)
	pair.write(TEXT, payload)
	with writer_pointer(pair, "format_send"):
		for count in (0, 1, 2, 16, 59, 60, 61, 255, 320):
			init(pair)
			pair.write(DEST, bytes(321))
			pair.write(FIELD+44, 0xfffffffe)
			require(pair.call("format_send", WRITER, FIELD, TEXT, count, results=1) == 0)
			m = pair.original
			require(m.read(CURSOR) == DEST+count)
			require(m.read(FIELD+44) == (count-2) & 0xffffffff)
			require(m.cpu.mem_read(DEST, count+1) == payload[:count]+b"\0")

		with pair.intercept("format_put"):
			def accept(m, ctx, byte, *_):
				m.events.append((ctx, byte))
				return ctx+4 if len(m.events) <= capacity else 0

			pair.mock("format_put", accept)
			for capacity in range(65):
				init(pair)
				value = pair.call("format_send", WRITER, FIELD, TEXT, 64, results=1)
				m = pair.original
				require(value == (0 if capacity == 64 else 0xffffffff))
				require(m.read(FIELD+44) == capacity)
				require(m.read(FIELD+8) == (CURSOR+256 if capacity == 64 else 0))
				require(m.events == [(CURSOR+i*4, byte) for i, byte in enumerate(payload[:capacity+1][:64])])


def integer(pair, word, code, flags, precision, width, prefix, leading=0, body=None):
	init(pair, word, prefix, precision, width, flags, leading, body)
	pair.call("format_integer", FIELD, ord(code))
	m = pair.original
	p, size = m.read(FIELD+12), m.read(FIELD+24)
	require(p+size == BUFFER+60 and size <= 23)
	require(m.read(BUFFER+60, 1) == 0x7e)
	if body is None:
		magnitude = (1 << 64)-word if code in "di" and (word & SIGN) else word
		expected = format(magnitude, code if code in "oxX" else "d").encode()
		if not word and not precision:
			expected = b""
		if code == "o" and flags & ALT and not expected.startswith(b"0"):
			expected = b"0"+expected
		require(segment(m, p, size) == expected, hex(word), code, expected)


def integers(pair, rng):
	for word, code, flags, precision in product((0, 1, 9, 10, 15, 16, 0x7fffffff, 0xffffffff, 1 << 32, SIGN-1, SIGN, MASK),
			"diuoxX", (0, ALT, ZERO, ZERO | ALT, ZERO | LEFT), (-1, 0, 1, 10, 24)):
		integer(pair, word, code, flags, precision, 25, 2)
	for code, stop in product("diuoxX", range(39, 61)):
		integer(pair, MASK-1024, code, ALT, -1, 0, 0, body=BUFFER+stop)
	for _ in range(400):
		integer(pair, rng.getrandbits(64), rng.choice("diuoxX"), rng.randrange(32), rng.randrange(-4, 24),
			rng.randrange(-1, 35), rng.randrange(5), rng.randrange(4))


def verify(pair):
	rng = Random(0x43c6c)
	pair.reset(rng.randbytes(65536))
	search(pair)
	put(pair)
	send(pair, rng)
	integers(pair, rng)
