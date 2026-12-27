"""Compare the command slot, diagnostic reports and byte operations."""
from itertools import product
from random import Random
from struct import pack

from machine import require
import reports

HEAD = 0x20002440
PENDING = HEAD + 7
COMMAND = HEAD + 0x7c
TEXT = 0x20000900
DEBUG = 0x20002027
SOURCE = 0x20005000
DEST = 0x20006000


def memory(pair, rng):
	pair.reset(rng.randbytes(65536))
	for length in (*range(35), 63, 64, 65, 92, 96, 127, 255, 512, 1024):
		# Compare the requested interval with independent bytes. The paired
		# machines also compare all RAM on both sides of each buffer.
		for alignment, offset in product(range(4), repeat=2):
			src, dest = SOURCE + offset, DEST + alignment
			expected = pair.original.cpu.mem_read(src, length) if length else b""
			if length:
				pair.write(dest, bytes(byte ^ 255 for byte in expected))
			pair.call("copy_bytes", dest, src, length)
			if length:
				require(pair.original.cpu.mem_read(dest, length) == expected)
		if length:
			pair.write(DEST, rng.randbytes(length))
		pair.call("copy_aligned", DEST, SOURCE, length)
		if length:
			require(pair.original.cpu.mem_read(DEST, length) == pair.original.cpu.mem_read(SOURCE, length))
		for word in (0, 0x80, 0xff, 0x1234abcd, rng.getrandbits(32)):
			pair.call("fill_pattern", DEST, length, word)
			pair.call("fill_bytes", DEST, length, word)
			if length:
				require(pair.original.cpu.mem_read(DEST, length) == bytes([word & 255])*length)
		pair.call("clear_bytes", DEST, length)
		if length:
			require(pair.original.cpu.mem_read(DEST, length) == bytes(length))


def reverse(pair, rng):
	# A Unicorn write hook changes the conditional stores at 0x29cda.
	# Use plain RAM for bounds and a separate mapped page for write order.
	for alignment, length in product(range(4), (*range(36), 63, 64, 65, 92, 255, 512)):
		at = DEST + alignment
		word = rng.getrandbits(32)
		pair.write(at-8, b"!"*(length+16))
		pair.call("pattern_backward", at, length, word)
		pair.call("fill_backward", at, length, word)
		require(pair.original.cpu.mem_read(at-8, length+16) == b"!"*8 + bytes([word & 255])*length + b"!"*8)
		pair.call("clear_backward", at, length)
		require(pair.original.cpu.mem_read(at-8, length+16) == b"!"*8 + bytes(length) + b"!"*8)
		pair.call("pattern_backward", 0x40008000 + alignment, length, word)
		require(sum(event[2] for event in pair.original.events) == length)


def packet(pair, fields, extra):
	pair.write(COMMAND, pack("<5H2x5f2i3f", fields, extra, 61337, 220, 28,
		-12.5, 0.125, 123.996, 0.123456, 4250, -2147483648, 177, -0.5, 345.75, -9.625))
	pair.write(COMMAND + 0x54, TEXT)
	pair.write(COMMAND + 0x58, 252, 1)


def commands(pair, rng):
	pair.reset(rng.randbytes(65536))
	pair.write(TEXT, b"card/test.gcode\0")
	for buffered in (False, True):
		reports.configure(pair, buffered)
		for mask in (0, 0xffffffff, *(1 << i for i in range(32)), *(rng.getrandbits(32) for i in range(60))):
			packet(pair, mask & 0xffff, mask >> 16)
			pair.call("print_command", COMMAND)
			text = reports.output(pair.original)
			require(text.endswith(b"\n" if buffered else b"\r\n"))
			if mask == 0xffffffff:
				require(text.startswith(b"N61337 M220 G28 T252  X-12.50"))
				require(b" S-2147483648 P177" in text and b"card/test.gcode" in text)
		packet(pair, 0x86ff, 7)
		for debug in (0, 1, 2, 255):
			pair.write(DEBUG, debug, 1)
			pair.call("echo_command", COMMAND)
			require(reports.output(pair.original).startswith(b"Echo:") == bool(debug & 1))
			for head, pending in product((0, 1, 2, 255), (0, 1, 2, 255)):
				pair.write(HEAD, head, 1)
				pair.write(PENDING, pending, 1)
				value = pair.call("peek_command", results=1)
				require(value == (COMMAND + 92*head if pending else 0))
				pair.call("finish_command", COMMAND)
				expected = 0 if not head else (head + 1) & 255
				require(pair.original.read(HEAD, 1) == (expected if pending else head))
				require(pair.original.read(PENDING, 1) == max(pending-1, 0))
				require(bool(reports.output(pair.original)) == bool(pending and debug & 1))


def verify(pair):
	with pair.intercept("buffer_write"):
		verify_calls(pair)


def verify_calls(pair):
	rng = Random(0x26f54)
	memory(pair, rng)
	reverse(pair, rng)
	commands(pair, rng)
