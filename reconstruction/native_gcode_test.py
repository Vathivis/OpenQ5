# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Byte-level checks for the native parser, without any command dispatch."""
from decimal import Decimal, ROUND_HALF_UP
from functools import reduce
from operator import xor
from random import Random
from struct import unpack_from

from machine import SRAM, require
from native_model import Algorithms

READER = SRAM+0x1000
PENDING, COMMAND, COMMENT, DUPLICATE, RESEND, INVALID, HALT = range(7)


def numbered(n, command):
	text = f"N{n} {command}".encode()
	return text+b"*"+str(reduce(xor, text)).encode()


class Stream:
	def __init__(self):
		self.arm = Algorithms("gcode", "gcode")
		self.total = self.lines = 0

	def byte(self, value):
		self.total += 1
		return self.arm.call("read_code", READER, value)

	def line(self, raw, expected, *, end=10):
		if isinstance(raw, str):
			raw = raw.encode()
		for value in raw:
			require(self.byte(value) == PENDING, raw)
		self.lines += 1
		actual = self.byte(end)
		require(actual == expected, raw, actual, expected)
		cmd = self.arm.memory(READER, 284)
		number, code, present, *args = unpack_from("<3I26i", cmd)
		group = cmd[116:117]
		self.last, = unpack_from("<I", cmd, 280)
		if expected not in (COMMAND, HALT):
			require(not present and group == b"\0", "stale command")
			return
		values = {chr(i+65): v for i, v in enumerate(args) if present & 1 << i}
		return number, group.decode()+str(code), values, cmd[117:277].split(b"\0")[0].decode()


def run():
	s = Stream()
	require(s.line(" g1x+.12345 y-3.51235Z5.E0.00004f1500;G28", COMMAND) ==
		(0, "G1", {"X": 1235, "Y": -35124, "Z": 50000, "E": 0, "F": 15000000}, ""))
	require(s.line("G28 X Y Z", COMMAND)[2] == {"X": 0, "Y": 0, "Z": 0})
	require(s.line("M117 Hello Q5  ", COMMAND)[3] == "Hello Q5")
	for m in (20, 23, 28, 29, 30, 32, 36):
		require(s.line(f"M{m} 1:/some file.gcode  ", COMMAND)[3] == "1:/some file.gcode")
	require(s.line("T0", COMMAND, end=-1) == (0, "T0", {}, ""))
	require(s.line("M105", COMMAND, end=13)[1] == "M105")
	for text in ("", "  ", "\t;comment", "(note)", "%", ";"+"n"*1024):
		s.line(text, COMMENT)
	for bad in ("G1 X", "G", "M-1", "T65536", "G1X. Z3", "G1X-.", "G1X--1", "G1X+",
			"G1X1x2", "G1Z1.2.3", "G1X214748.36475", "G1X-214749", "G1X1G28",
			"G28M105", "N4294967296 G0", "G1 X1\0 M112", b"G1 X2\xff", "G1 Z1"+" "*160+"M112"):
		s.line(bad, INVALID)
	require(s.line("G1 X214748.3647", COMMAND)[2]["X"] == 2**31-1)
	for bad in ("M105*", "M105*400", "M105*-2", "G1 X2*0*0", "M117 hello*foo"):
		s.line(bad, RESEND)

	require(s.line(numbered(1, "G1 X5"), COMMAND) == (1, "G1", {"X": 50000}, ""))
	s.line(numbered(1, "G1 X5"), DUPLICATE)
	s.line(numbered(3, "G1 X5"), RESEND)
	s.line(numbered(2, "G1 X5").replace(b"X5", b"X6"), RESEND)
	require(s.last == 1)
	require(s.line(numbered(2, "M23 long file.gco"), COMMAND)[3] == "long file.gco")
	require(s.line("N999 M112*0", HALT)[1] == "M112")
	require(s.line("N777 M81", HALT)[1] == "M81" and s.last == 2)
	s.line("N27 M110 N100", COMMAND)
	require(s.last == 100)
	s.line("N61 M105", DUPLICATE)
	s.line("N60 M105", RESEND)
	s.line("N101 M105", COMMAND)
	s.line("N65535 M110", COMMAND)
	s.line("N0 M105", COMMAND)
	require(s.last == 0)
	rng = Random(260103)
	for n in range(1, 257):
		x = f"{rng.randint(-105, 105)}.{rng.randrange(10000000):07}"
		e = f"{rng.randint(-10, 10)}.{rng.randrange(10000000):07}"
		line = numbered(n, f"G1X{x}E{e}")
		expected = {a: int((Decimal(v)*10000).to_integral_value(rounding=ROUND_HALF_UP))
			for a, v in (("X", x), ("E", e))}
		require(s.line(line, COMMAND) == (n, "G1", expected, ""))
		s.line(line, DUPLICATE)
		require(s.last == n)
	print(f"PASS {s.lines} framed lines, {s.total} bytes, decimal rounding, text, resend, repeats and stops")


if __name__ == "__main__":
	run()
