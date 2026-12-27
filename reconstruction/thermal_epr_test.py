"""Check settings field reports in both console modes, with unaligned offsets."""
from itertools import product
from struct import pack

from machine import require
import reports

MIRROR = 0x20009a28
LABEL = 0x20006001


def tool(offset):
	return f"Extr.{(offset - 200)//100 + 1} ".encode() if 200 <= offset < 800 else b""


def verify(pair):
	with pair.intercept("buffer_write"):
		for buffered in (False, True):
			pair.reset()
			reports.configure(pair, buffered)
			tail = b"\n" if buffered else b"\r\n"
			for byte in range(256):
				pair.call("report_byte", byte)
				require(reports.output(pair.original) == bytes([byte]))
			for offset in (-0x80000000, -1, 0, 199, 200, 201, 299, 300, 499, 500, 699, 700, 799,
					800, 801, 1028, 0x7fffffff):
				pair.call("epr_tool", offset)
				require(reports.output(pair.original) == tool(offset))
			for offset, label in product((0, 1, 2, 3, 125, 199, 200, 254, 299, 300, 799, 800, 1028),
					(b"", b"steps per mm", b"probe\x80")):
				pair.write(LABEL, label + b"\0")
				for kind, size, name in ((0, 1, "epr_byte"), (1, 2, "epr_int16"), (2, 4, "epr_int32")):
					high = 1 << (size*8 - 1)
					for word in (0, 1, high - 1, high, high + 1, 2*high - 1):
						pair.write(MIRROR+offset, word, size)
						pair.call(name, offset, LABEL)
						value = word - 2*high if kind and word >= high else word
						prefix = f"EPR:{kind} {offset} {value} ".encode()
						require(reports.output(pair.original) == prefix + tool(offset) + label + tail)
				for data, precision in product((0, 0x80000000, 0x3f800000, 0xc0180000, 0x41000000,
						0x7f800000, 0xff800000, 0x7fc00000, 0x7f800001), (0, 2, 3, 4, 7)):
					pair.write(MIRROR + offset, pack("<I", data))
					pair.call("epr_float", offset, LABEL, precision)
					out = reports.output(pair.original)
					require(out.startswith(f"EPR:3 {offset} ".encode()) and out.endswith(tool(offset)+label+tail))
