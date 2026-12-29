"""Verify the independent rejected-upload state in foreground and drain."""
from collections import Counter

from machine import require
from receiver import TICKS, TIME, WAITS
from reports import output
from sd_blocks import LOCKS
from sd_board_capture import FINISH
from sd_board_complete import foreground
from sd_board_open_attempt import begin, check_attempt
from sd_board_resume import FAN, JOB
from sd_board_swap import ORIGINAL, card
from sd_files import FILE
from sd_main_loop import WRITING
from sd_provider_drain import RecordService, boot
from sd_provider_open_attempt import AFTER, END, LINE, RECORD_ERROR, REPLY, START, check, prepare, replies
from sd_record_service import DRAIN_RECORD, MAIN_RECORD
from sd_scan import BUFFERED, DEBUG, PENDING

START_PACKET = START+b"\n"+LINE+b"\n"
END_PACKET = END+b"\n"+AFTER+b"\n"
WAIT = 1001
PERIODS = 6


def held(b):
	m = b.m
	require(m.read(WRITING, 1) == 2 and not m.read(FILE) and not m.read(LOCKS))
	require(not m.read(FAN, 1) and not m.read(PENDING, 1) and not b.played)
	require(b.requests == [(28, JOB[3:])])


def wait_for_host(b):
	m = b.m
	for i in range(2):
		foreground([b], ("no input", i))
		require(not b.uart[-1])
		held(b)
	start = m.read(TICKS)
	for n in range(1, PERIODS+1):
		m.events.clear()
		for _ in range(WAIT):
			b.interrupt("systick_irq")
		require(m.read(TICKS)-m.read(TIME) == WAIT)
		foreground([b], ("idle", n))
		require(b.uart[-1] == b"wait\r\n" and m.read(WAITS, 1) == n)
		require(m.read(BUFFERED, 1) == (n == PERIODS))
		held(b)
	require(m.read(TICKS)-start == PERIODS*WAIT)


def dropped(b, line, echo):
	b.send(line+b"\n")
	require(b.uart[-1] == line+b"\n"+REPLY+RECORD_ERROR+(b"Echo:"+echo+b"\r\n")*2)
	require([(s.where, s.line, s.writing) for s in b.samples[-2:]] ==
		[(MAIN_RECORD, line, 2), (FINISH, line, 2)])
	held(b)


def accepted(b):
	b.send(AFTER+b"\n")
	require(b.uart[-1] == AFTER+b"\n"+replies(2)[3])
	require(b.m.read(FAN, 1) == 31 and not b.m.read(WRITING, 1))
	require(not b.played and not b.m.read(FILE) and not b.m.read(LOCKS))


def no_writer(b, before, mark, index, dispatched):
	for name in ("q5_dispatch_command", "q5_dispatch_m"):
		require(b.visits[name]-before[name] == dispatched)
	for name in ("q5_file_close", "q5_file_write", "q5_file_sync", "q5_fat_sync"):
		require(b.visits[name] == before[name])
	require(b.visits["q5_file_open"]-before["q5_file_open"] == 1)
	require(b.requests == [(28, JOB[3:])])
	check_attempt(b, mark, index)
	b.check()


def delayed(sections, entries, k, index, reset):
	v = card(ORIGINAL, clusters=k)
	b = boot(sections, entries, v)
	prepare(b, False)
	mark = begin([b], index)
	before = b.visits.copy()
	b.queue_serial(START_PACKET)
	for i in range(2):
		foreground([b], i)
		require(b.uart[-1] == replies(2)[i])
		held(b)
	wait_for_host(b)
	dropped(b, b"M28 SECOND.GCO", b"M28 SECOND.GCO")
	dropped(b, b"M106 S88", b"M106  S88")
	require(b.records == [0, 0, 0])
	no_writer(b, before, mark, index, 1)
	if reset:
		n = boot(sections, entries, v, dict(b.disk.blocks))
		require(not n.m.read(WRITING, 1) and not n.m.read(FAN, 1))
		calls = n.visits["q5_dispatch_command"]
		accepted(n)
		require(n.visits["q5_dispatch_command"] == calls+1)
		require(not n.records and not n.requests and n.disk.blocks == b.disk.blocks)
		n.check()
		extra = len(n.served)
	else:
		b.send(END+b"\n")
		require(b.uart[-1] == END+b"\n"+replies(2)[2] and b.records == [0, 0, 0, 1])
		require(not b.m.read(WRITING, 1) and not b.m.read(FAN, 1))
		no_writer(b, before, mark, index, 1)
		accepted(b)
		no_writer(b, before, mark, index, 2)
		extra = 0
	return dict(boots=1+int(reset), faults=1, idle_replies=PERIODS, reset_without_end=int(reset),
		delayed_end=int(not reset), discarded_lines=len(b.records), sdio=len(b.served)+extra)


class DelayedDrain(RecordService):
	def advance(self):
		super().advance()
		if not self.in_drain:
			return
		# The drain is suspended at the third receive. The two real
		# timer handlers finished motion. No end marker has arrived.
		require(self.passes == [5, 5, 5] and self.records == [0])
		require(output(self.m) == START_PACKET+b"".join(replies(2)[:2]))
		held(self)
		start = self.m.read(TICKS)
		for _ in range(PERIODS*WAIT):
			self.interrupt("systick_irq")
		require(self.m.read(TICKS)-start == PERIODS*WAIT)
		held(self)
		self.queue_serial(END_PACKET)


def delayed_drain(sections, entries, k, index):
	v = card(ORIGINAL, clusters=k)
	b = DelayedDrain(sections, entries, bytes(2048), False)
	b.attach(v, 2, v.blocks, False)
	b.start(0x5c)
	b.m.write(DEBUG, 1, 1)
	prepare(b, True)
	mark = begin([b], index)
	before = b.visits.copy()
	b.queue_serial(START_PACKET)
	b.drain(3)
	require(b.passes == [5, 5, 5, 0, 0] and b.records == [0, 1])
	require(b.uart[-1] == END_PACKET+b"".join(replies(2)[2:]))
	require([(s.line, s.writing) for s in b.samples if s.where == DRAIN_RECORD] == [(LINE, 2), (END, 2)])
	require([(s.line, s.writing) for s in b.samples if s.where == FINISH] ==
		[(START, 2), (LINE, 2), (END, 0), (AFTER, 0)])
	require(b.m.read(FAN, 1) == 31 and not b.m.read(WRITING, 1) and not b.m.read(PENDING, 1))
	no_writer(b, before, mark, index, 2)
	return dict(boots=1, faults=1, delayed_drain=1, discarded_lines=2, sdio=len(b.served))


def verify(sections, entries):
	total = Counter(check(sections, entries, guarded=True))
	require(total["executed_upload"] == 0 and total["discarded"] == total["refused"] == 30)
	for index, k in enumerate((1000, 5000, 90000)):
		for reset in (False, True):
			total.update(delayed(sections, entries, k, index, reset))
		total.update(delayed_drain(sections, entries, k, index))
	return dict(total)
