"""Exercise the mapped serial callers with an explicit nonzero recording reply."""
from collections import Counter

from machine import require
from receiver import LAST, LENGTH
from sd_board_capture import FINISH, boot, compare, feed, snapshot
from sd_board_capture_drain import SETUP, DrainBoard, drain
from sd_board_resume import FAN
from sd_command_service import CARD_COMMAND, request, resume
from sd_main_loop import MOVES, WRITING
from sd_record_service import DRAIN_RECORD, MAIN_RECORD
from sd_scan import PENDING

START = b"M28 PRINT.GCO\n"
LINE = b"M106 S77\n"
AFTER = b"M106 S31\n"


class Supplied(DrainBoard):
	def command(self, u, pc, width, code):
		self.samples.append(snapshot(self.m, CARD_COMMAND))
		self.requests.append(request(self.m, code))
		require(self.requests == [(28, b"PRINT.GCO")])
		self.m.write(WRITING, 2, 1)
		resume(self.m, pc, self.original)

RESET_LINE = b"N80 M110\n"
START_ACK = b"ok 0\r\nEcho:M28 PRINT.GCO\r\n"
FIRST_ACK = b"ok 0\r\n"+b"Echo:M106  S77\r\n"*2


def sequence(boards, draining, request_error=b"", record_error=b""):
	b = boards[-1]
	m = b.m
	if draining:
		for data in SETUP[:2]:
			for a in boards:
				a.queue_serial(data)
				a.respond()
				a.run_to_poll(a.resume)
			compare(boards, data)
		require(m.read(MOVES) == 5)
	entry = b.visits["q5_dispatch_m"]
	start_ack = START_ACK.replace(b"Echo:", request_error+b"Echo:", 1)
	first_ack = FIRST_ACK.replace(b"Echo:", record_error+b"Echo:", 1)
	if draining:
		packet = START+LINE+RESET_LINE+b"M2"
		samples = drain(boards, packet, 1, 3, 2)
		require(b.uart[-1] == packet+start_ack+first_ack+b"ok\r\n")
		site = DRAIN_RECORD
	else:
		samples, uart = feed(boards, START)
		require(uart == START+start_ack)
		more, uart = feed(boards, LINE)
		require(uart == LINE+first_ack)
		samples += more
		require(feed(boards, RESET_LINE) == ([], RESET_LINE+b"ok\r\n"))
		site = MAIN_RECORD
	require([(s.where, s.line, s.writing) for s in samples] ==
		[(CARD_COMMAND, START[:-1], 0), (FINISH, START[:-1], 2),
		(site, LINE[:-1], 2), (FINISH, LINE[:-1], 2)])
	require(m.read(LAST) == 80 and not m.read(LENGTH, 1) and not m.read(FAN, 1))
	require(b.records == [0] and b.requests == [(28, b"PRINT.GCO")])
	require(b.visits["q5_dispatch_m"] == entry+1)

	def partial(data, size):
		require(feed(boards, data) == ([], data))
		require(m.read(LENGTH, 1) == size and m.read(WRITING, 1) == 2)
		require(not m.read(PENDING, 1) and not m.read(FAN, 1))

	def line(data, parsed, echo, end=False):
		observed, reply = feed(boards, data)
		require([(s.where, s.line, s.writing) for s in observed] ==
			[(MAIN_RECORD, parsed, 2), (FINISH, parsed, 0 if end else 2)])
		require(reply == data+b"ok 80\r\n"+record_error+(b"Echo:"+echo+b"\r\n")*2)
		require(not m.read(FAN, 1) and m.read(LAST) == 80)
		require(b.visits["q5_dispatch_m"] == entry+1)

	# M110 does not publish a command. In the drain case M2 is already
	# waiting in the input ring when the foreground gets control again.
	partial(b"" if draining else b"M2", 2)
	partial(b"", 2)
	line(b"90\n", b"M290", b"M290 ")
	line(b"M117 done M29\n", b"M117 done M29", b"M117 done M29")
	line(b"M106 S88 ;M29\n", b"M106 S88 ", b"M106  S88")
	partial(b"M29", 3)
	partial(b"", 3)
	line(b"\n", b"M29", b"M29 ", True)
	more, uart = feed(boards, AFTER)
	require([(s.where, s.line, s.writing) for s in more] == [(FINISH, AFTER[:-1], 0)])
	require(uart == AFTER+b"ok 80\r\nFanspeed:31\r\nEcho:M106  S31\r\n")
	require(b.visits["q5_dispatch_m"] == entry+2 and m.read(FAN, 1) == 31)
	require(b.records == [0, 0, 0, 0, 1] and not m.read(WRITING, 1))
	require(b.requests == [(28, b"PRINT.GCO")])
	return dict(boots=1, serial_bytes=b.interrupts["usart3_irq"], drain=int(draining),
		main=5-int(draining), ends=1, post_end=1)


def verify(sections, entries, raw=None, offsets=None):
	total = Counter()
	for draining in (False, True):
		boards = boot(sections, entries, raw, offsets, Supplied)
		total.update(sequence(boards, draining))
	return dict(total)
