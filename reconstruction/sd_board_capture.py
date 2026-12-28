"""Inspect the actual primary UART line and command slot at the recording calls."""
from collections import namedtuple
from struct import unpack_from

import board_link as bl
from board_card import CardBoard
from command_input import checksum
from machine import REGS, require
from receiver import COMMENT, LAST, LENGTH, NUMBER, RESENDS, TEXT
from reports import output
from sd_board_mount import models
from sd_board_resume import FAN
from sd_command_service import CARD_COMMAND
from sd_main_loop import WRITING
from sd_record_service import MAIN_RECORD
from sd_scan import DEBUG, HEAD, LINE, PENDING, SLOT

Sample = namedtuple("Sample", "where line text fields extra number last writing slot buffer uart")
FINISH = 0


def snapshot(m, where):
	# A reused command slot contains old fields and an old text pointer.
	# Follow that pointer only when this command actually owns the text.
	require(m.read(PENDING, 1) == 1 and not m.read(HEAD, 2))
	require(not m.read(LENGTH, 1) and not m.read(COMMENT, 1))
	slot = bytes(m.cpu.mem_read(SLOT, 0x5c))
	buffer = bytes(m.cpu.mem_read(LINE, 96))
	fields, extra = unpack_from("<HH", slot)
	require(not slot[89] and m.read(TEXT, 1) == bool(fields & 0x8000))
	line = buffer[:buffer.index(0)]
	text = None
	if fields & 0x8000:
		start = m.read(SLOT+84)-LINE
		require(0 <= start <= len(line))
		text = line[start:]
	return Sample(where, line, text, fields, extra, m.read(NUMBER), m.read(LAST),
		m.read(WRITING, 1), slot, buffer, output(m))


class Observe:
	def __init__(self, *args):
		super().__init__(*args)
		self.samples = []
		self.at(self.entries["q5_finish_command"], self.finish)

	def command(self, *args):
		self.samples.append(snapshot(self.m, CARD_COMMAND))
		super().command(*args)

	def record(self, *args):
		self.samples.append(snapshot(self.m, MAIN_RECORD))
		super().record(*args)

	def finish(self, u, pc, width, unused):
		require(u.reg_read(REGS[0]) == SLOT)
		self.samples.append(snapshot(self.m, FINISH))


class CaptureBoard(Observe, CardBoard):
	pass


def boot(sections, entries, raw, offsets, driver=CaptureBoard):
	boards = []
	for code, table, image in models(sections, entries, raw, offsets):
		b = driver(code, table, bytes(2048), True, image)
		b.start(0x5a)
		require(not b.samples and not b.m.read(WRITING, 1) and not b.m.read(LAST))
		# Enable the command echoes to tell service entry and completion apart.
		b.m.write(DEBUG, 1, 1)
		boards.append(b)
	bl.compare(boards, "capture reset")
	return boards


def compare(boards, label):
	bl.compare(boards, label)
	for b in boards:
		require(b.samples == boards[0].samples and b.uart == boards[0].uart)
		require(b.requests == boards[0].requests and b.records == boards[0].records)


def feed(boards, data, left=0):
	first = len(boards[0].samples)
	for b in boards:
		if data:
			require(len(data) < 96)
			queue = b.queue_serial(data)
		else:
			b.m.events.clear()
			queue = b.m.read(bl.CONSOLE+16)
		b.respond()
		b.run_to_poll(b.resume)
		b.advance()
		require((b.m.read(queue+96)-b.m.read(queue+100)) % 96 == left, data, left)
		require(not b.m.read(PENDING, 1))
	compare(boards, data)
	b = boards[0]
	return b.samples[first:], b.uart[-1]


def line(boards, data, expected, fields, text=None, *, extra=0, command=False, end=False, left=0):
	samples, uart = feed(boards, data, left)
	require(len(samples) == 2, data, samples, uart)
	start, finish = samples
	require(start.where == (CARD_COMMAND if command else MAIN_RECORD) and finish.where == FINISH)
	require(start.line == expected and start.text == text, data, start.line, start.text)
	require((start.fields, start.extra) == (fields, extra), data, start.fields, start.extra)
	require(start.writing == int(not command) and start.slot == finish.slot and start.buffer == finish.buffer)
	require(start.uart.endswith(b"ok %d\r\n" % start.number), start.uart)
	if command:
		number = unpack_from("<H", start.slot, 6)[0]
		require(boards[0].requests[-1] == (number, text))
		require(finish.writing == (number == 28))
		require(finish.uart == start.uart)
	else:
		require(boards[0].records[-1] == end and finish.writing == int(not end))
	require(boards[0].m.read(WRITING, 1) == finish.writing)
	echo = uart[len(finish.uart):]
	require(echo.startswith(b"Echo:") and echo.endswith(b"\r\n") and echo.count(b"Echo:") == 1, echo)
	require(uart == start.uart+echo*(1 if command else 2), uart, start.uart, echo)
	return start, echo


def quiet(boards, data, suffix=b"", *, length=0):
	samples, uart = feed(boards, data)
	require(not samples and uart.endswith(suffix), data, samples, uart)
	require(boards[0].m.read(LENGTH, 1) == length)


def numbered(data):
	return data+b"*%d" % checksum(data)


def numbers(boards):
	quiet(boards, b"N7 M110\n", b"ok\r\n")
	m = boards[0].m
	require(m.read(LAST) == m.read(NUMBER) == 7)
	first = numbered(b"N8 g1 F600")
	s, echo = line(boards, first+b"\n", first, 0x105)
	require(s.last == s.number == 8 and echo == b"Echo:N8 G1  F600.00\r\n")
	quiet(boards, b"N9 G1 F700*0\n", b"Resend:9\r\nok\r\n")
	require(m.read(LAST) == 8 and m.read(NUMBER) == 9 and m.read(RESENDS, 1) == 14)
	second = numbered(b"N9 G1 F700")
	s, _ = line(boards, second+b"\n", second, 0x105)
	require(s.last == s.number == 9 and m.read(RESENDS, 1) == 255)
	quiet(boards, second+b"\n", b"skip 9\r\nok\r\n")
	# The text parser overwrites the star before the checksum case can run.
	for data, text, wrong, end in ((b"N10 M117 Status as text", b"Status as text", 0, False),
			(b"N11 M29 END.GCO", b"END.GCO", 9, True)):
		require(checksum(data) != wrong)
		s, _ = line(boards, data+b"*%d\n" % wrong, data, 0x8003, text, end=end)
		require(s.last == s.number == (11 if end else 10))
		require(s.buffer.startswith(data+b"\0%d\0" % wrong))


def boundaries(boards):
	line(boards, b"M28\n", b"M28", 0x8002, b"", command=True)
	quiet(boards, b";no command: G1 X20\n")
	quiet(boards, b"G1 F7", length=5)
	line(boards, b"50;ignored: M29\n", b"G1 F750", 0x104)
	line(boards, b"M117 ready:M106 S29\r\n", b"M117 ready", 0x8002, b"ready", left=len(b"M106 S29\r\n"))
	line(boards, b"", b"M106 S29", 0x402, left=1)
	quiet(boards, b"")
	line(boards, b"M28 inner.gco\n", b"M28 inner.gco", 0x8002, b"inner.gco")
	full = b"G1".ljust(95, b" ")
	quiet(boards, full[:60], length=60)
	line(boards, full[60:]+b"\n", full, 4)
	quiet(boards, full[:60], length=60)
	quiet(boards, full[60:]+b" \n", b"Resend:12\r\nok\r\n")
	line(boards, b"M29\0", b"M29", 0x8002, b"", end=True)
	# Outside a recording session, M29 is an ordinary dispatch with no card call.
	samples, uart = feed(boards, b"M29\n")
	require(len(samples) == 1 and samples[0].where == FINISH and uart.endswith(b"Echo:M29 \r\n"))


def exercise(boards):
	s, _ = line(boards, b"M28   Mixed File.gco*77\n", b"M28   Mixed", 0x8002, b"Mixed", command=True)
	require(s.buffer.startswith(b"M28   Mixed\0File.gco*77\0"))
	s, echo = line(boards, b"G1 X1.250 Y-4 E.03 ; :N12\n", b"G1 X1.250 Y-4 E.03 ", 0x5c)
	require(echo == b"Echo:G1  X1.25 Y-4.00 E0.0300\r\n" and unpack_from("<I", s.slot, 84)[0] == LINE+6)
	line(boards, b"M106 S45 (note) Z10\n", b"M106 S45 (note) Z10", 0x402)
	line(boards, b"G1 F88%X9\n", b"G1 F88%X9", 0x104)
	extended = b"G1X.1Y.2Z.3E.4F900I1J2R3D4H5"
	s, echo = line(boards, extended+b"\n", extended, 0x117c, extra=47)
	require(unpack_from("<f", s.slot, 52)[0] == 5 and b"D4" not in echo and b"H5" not in echo)
	numbers(boards)
	boundaries(boards)
	b = boards[-1]
	require(b.requests == [(28, b"Mixed"), (28, b"")] and b.records == [0]*7+[1]+[0]*5+[1], b.records)
	require(not b.m.read(WRITING, 1) and not b.m.read(FAN, 1))
	require(b.visits["q5_dispatch_command"] == 3)
	return dict(resets=1, commands=b.visits["q5_finish_command"], polls=len(b.stages)-4, serial_bytes=b.interrupts["usart3_irq"],
		requests=len(b.requests), records=len(b.records), finishes=sum(s.where == FINISH for s in b.samples))


def verify(sections, entries, raw=None, offsets=None):
	return exercise(boot(sections, entries, raw, offsets))
