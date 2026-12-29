"""Preserve the serial M28 refusal control with its original command dispatch."""
from collections import Counter

from machine import require
from sd_blocks import LOCKS
from sd_board_capture import FINISH
from sd_board_capture_drain import SETUP
from sd_board_complete import foreground
from sd_board_open_attempt import CASES, FAILED, begin, check_attempt
from sd_board_resume import FAN, JOB
from sd_board_swap import ORIGINAL, card
from sd_command_service import CARD_COMMAND
from sd_files import FILE
from sd_main_loop import MOVES, WRITING
from sd_provider_drain import boot, readback
from sd_provider_missing import ERROR as REQUEST_ERROR
from sd_provider_record_errors import ERROR as RECORD_ERROR
from sd_record_service import DRAIN_RECORD, MAIN_RECORD
from sd_scan import PENDING

START = b"M28 "+JOB[3:]
LINE = b"M106 S77"
END = b"M29"
AFTER = b"M106 S31"
LINES = (START, LINE, END, AFTER)
BURST = b"\n".join(LINES)+b"\n"
REPLY = b"ok 0\r\n"


def prepare(b, drain):
	if drain:
		for data in SETUP[:2]:
			b.queue_serial(data)
			b.respond()
			b.run_to_poll(b.resume)
		require(b.m.read(MOVES) == 5)
	require(not b.m.read(FILE) and not b.m.read(LOCKS) and not b.m.read(WRITING, 1))
	require(not b.requests and not b.records and not b.m.read(FAN, 1))
	b.samples.clear()


def replies(state):
	start = REPLY+(REQUEST_ERROR if state != 1 else b"")+b"Echo:"+START+b"\r\n"
	line = REPLY+(RECORD_ERROR if state == 2 else b"" if state else b"Fanspeed:77\r\n")
	line += b"Echo:M106  S77\r\n"*(1+bool(state))
	end = REPLY+(RECORD_ERROR if state == 2 else b"")+b"Echo:M29 \r\n"*(1+bool(state))
	after = REPLY+b"Fanspeed:31\r\nEcho:M106  S31\r\n"
	return (start, line, end, after)


def burst(b, mark, index, state, drain):
	m = b.m
	expected = replies(state)
	queue = b.queue_serial(BURST)
	if drain:
		b.drain(3)
		require(b.passes == [5, 5, 5, 0, 0] and not m.read(MOVES))
		require(b.uart[-1] == BURST+b"".join(expected), b.uart[-1])
	else:
		for i, line in enumerate(LINES):
			foreground([b], line)
			require(b.uart[-1] == expected[i], i, b.uart[-1])
			require(m.read(WRITING, 1) == (state if i < 2 else 0))
			require(m.read(FAN, 1) == (31 if i == 3 else 77 if i and state == 0 else 0))
			if i == 0:
				check_attempt(b, mark, index)
	require(m.read(queue+96) == m.read(queue+100) and not m.read(PENDING, 1))
	require(m.read(FAN, 1) == 31 and not m.read(WRITING, 1))
	require(not m.read(FILE) and not m.read(LOCKS) and not b.played)
	require(b.requests == [(28, JOB[3:])] and b.records == ([0, 1] if state else []))
	site = DRAIN_RECORD if drain else MAIN_RECORD
	events = [(CARD_COMMAND, START, 0), (FINISH, START, state)]
	for line in (LINE, END):
		if state:
			events.append((site, line, state))
		events.append((FINISH, line, state if line == LINE else 0))
	events.append((FINISH, AFTER, 0))
	require([(s.where, s.line, s.writing) for s in b.samples] == events)


def exercise(sections, entries, k, index, drain, guarded):
	v = card(ORIGINAL, clusters=k)
	b = boot(sections, entries, v)
	prepare(b, drain)
	mark = begin([b], index)
	before = b.visits.copy()
	state = (2 if guarded else 0) if index in FAILED else 1
	burst(b, mark, index, state, drain)
	for name in ("q5_dispatch_m", "q5_dispatch_command"):
		require(b.visits[name]-before[name] == (2 if state else 4))
	for name in ("q5_file_write", "q5_file_close"):
		require(b.visits[name]-before[name] == int(state == 1))
	require(b.visits["q5_file_open"]-before["q5_file_open"] == 1)
	if index in FAILED:
		# The whole burst must leave exactly the card state of the
		# failed open, with no flush, file close or second request.
		check_attempt(b, mark, index)
	b.check()
	n = boot(sections, entries, v, dict(b.disk.blocks))
	lines = [LINE] if state == 1 else ORIGINAL.splitlines() if index in (0, 1) else []
	saved = readback(n, JOB, lines)
	require(n.disk.blocks == b.disk.blocks and not n.m.read(WRITING, 1))
	n.check()
	return dict(boots=2, drains=int(drain), faults=int(index is not None), refused=int(index in FAILED),
		executed_upload=int(state == 0), discarded=int(state == 2), saved=saved,
		sdio=len(b.served)+len(n.served))


def check(sections, entries, *, guarded):
	total = Counter()
	for k in (1000, 5000, 90000):
		for index in CASES:
			for drain in (False, True):
				total.update(exercise(sections, entries, k, index, drain, guarded))
	return dict(total)


def verify(sections, entries):
	return check(sections, entries, guarded=False)
