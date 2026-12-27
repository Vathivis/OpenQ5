"""Check complete UART messages, buffered chunks, signed limits and float encodings."""
from itertools import product
from random import Random
import struct

from machine import require
import uart

BUFFERED = 0x2000a22b
LABEL = 0x20000500


def configure(pair, buffered):
	def block(m, channel, address, count, _):
		require(channel == 2 and count < 4096)
		m.events.append(("packet", bytes(m.cpu.mem_read(address, count))))
	uart.configure(pair)
	pair.write(BUFFERED, int(buffered), 1)
	pair.mock("buffer_write", block)


def output(m):
	parts = []
	for event in m.events:
		if event[0] == "packet":
			parts.append(event[1])
		elif event[:3] == ("write", uart.USART3+4, 2):
			parts.append(bytes([event[3]]))
	return b"".join(parts)


def verify(pair):
	with pair.intercept("buffer_write"):
		verify_calls(pair)


def verify_calls(pair):
	rng = Random(0x238d0)
	pair.reset(rng.randbytes(65536))
	for offset, length in product(range(4), (0, 1, 2, 3, 5, 15, 16, 97)):
		text = bytes(rng.randrange(1, 256) for _ in range(length))
		pair.write(LABEL + offset, text + b"\0")
		dest = LABEL + 512 + 3 - offset
		require(pair.call("string_length", LABEL + offset, results=1) == length)
		require(pair.call("string_copy", dest, LABEL + offset, results=1) == dest)
		require(pair.call("string_append", dest, LABEL + offset, results=1) == dest)
		require(pair.original.string(dest) == text * 2)
	edges = [0, 1, 0x7fffff, 0x800000, 0x3f000000, 0x3f7fffff, 0x3f800000,
		0x3fc00000, 0x4effffff, 0x4f000000, 0x4f800000, 0x7f7fffff, 0x7f800000,
		0x7fc00000, 0x7f800001]
	for bits in [*(v ^ sign for v in edges for sign in [0, 0x80000000]), *(rng.getrandbits(32) for _ in range(300))]:
		for name in ("float_class", "float_to_uint", "float_to_int", "floor_float"):
			pair.call(name, bits, results=1)
	pair.write(LABEL, b"Z:\0")
	for buffered in (False, True):
		configure(pair, buffered)
		end = b"\n" if buffered else b"\r\n"
		for name, prefix, suffix in (("print_text", b"", b""), ("print_string", b"", b""),
				("output", b"", end), ("config_line", b"Config:", end), ("warning_text", b"Warning:", b""),
				("warning_line", b"Warning:", end), ("info_line", b"Info:", end), ("error_line", b"Error:", end)):
			for text in (b"", b"Z:", b"temperature", b"255\xff"):
				pair.write(LABEL, text + b"\0")
				pair.call(name, LABEL)
				require(output(pair.original) == prefix + text + suffix)
			if buffered:
				pair.call(name, 0)
		pair.write(LABEL, b"Z:\0")
		for value in [0, 1, 9, 10, 100, -1, -439, 2147483647, -2147483648]:
			for name in ("print_uint", "print_int", "label_int", "label_uint", "label_int_line",
					"label_uint_line", "config_int_line"):
				args = [value] if name.startswith("print_") else [LABEL, value]
				pair.call(name, *args)
				number = value & 0xffffffff if "uint" in name else value
				require(str(number).encode() in output(pair.original))
		samples = [0, 0x80000000, 1, 0x80000001, 0x7f800000, 0xff800000, 0x7fc00000, 0xff800001]
		for value in (0.125, -0.5, 0.49999997, -0.005, -1.99995, 10.02, 89.971, 1234.125, -99999.0):
			samples.append(struct.unpack("<I", struct.pack("<f", value))[0])
		for bits, decimals in product(samples, (0, 1, 2, 3, 6)):
			pair.call("print_float", bits, decimals, limit=500000)
			for name in ("report_prefix", "report_suffix", "config_float_line"):
				pair.call(name, LABEL, bits, decimals, limit=500000)
		pair.write(LABEL+64, struct.pack("<5f", 0.0, -0.4, 3.14, 8.57, 110.0))
		for count in (0, 1, 3, 5):
			pair.call("report_array", LABEL, LABEL+64, count, 3, limit=1000000)
