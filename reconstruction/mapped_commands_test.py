"""Check 16 mapped Q5 command sites with a linked SERVICE_MAIN board, without replies."""
from contextlib import ExitStack
from types import SimpleNamespace

from card_job_test import Services, ControlPanel
from machine import require
from mapped_commands import MappedCommands, ROUTES
from sd_blocks import LOCKS, VOLUME
from sd_board_capture_drain import SETUP
from sd_board_complete import foreground
from sd_board_job import DATA, LINES, handle, progress
from sd_board_mount import Volume, compare, send
from sd_board_resume import DONE, FAN, JOB
from sd_board_swap import card
from sd_command_service import SELECTED
from sd_files import FILE, POSITION
from sd_main_loop import MOVES, WRITING
from sd_position import ACTIVE, MOUNTED, OFFSET
from sd_provider_drain import RecordService
from sd_provider_missing import ERROR
from sd_provider_record_errors import ERROR as WRITE_ERROR
from sd_provider_retry import OLD, RetryService, fault
from sd_reopen import STATUS
from sd_scan import PENDING


def check(boards, label):
	compare(boards, label)
	a, b = boards
	require(a.served == b.served and a.local_join is None)
	if isinstance(a, Services):
		require(not a.call_frames and a.commands == b.commands and a.chip.access == b.chip.access)
	else:
		# There is one paused poll in the foreground frame.
		require(len(a.call_frames) == 1 and a.call_frames[0][0] == 0x10478)
		require(a.samples == b.samples and a.requests == b.requests and a.played == b.played)
		require(a.records == b.records)
	for board in boards:
		board.check()


def start(routes, sections, entries, volume, driver, stack=None):
	boards = []
	if stack:
		panel = ControlPanel(sections, entries)
	for original in (True, False):
		b = driver(sections, dict(entries), bytes(2048), False)
		if stack:
			# M24 and M25 enter full print and pause screens. Use the same
			# generated assets on both machines, overlaid on mapped pages.
			if original:
				routes.attach(b, callers=("q5_dispatch_m",))
				device = SimpleNamespace(attach=lambda m, original: panel.attach(m, original=True))
			else:
				device = panel
			b.connect(stack, device, volume, volume.blocks, False)
		else:
			b.attach(volume, 2, volume.blocks, False)
			if original:
				stock = routes.attach(b)
				b.at(stock["q5_finish_command"], b.finish)
				b.at(stock["q5_file_open"], b.open_file)
				if driver is RetryService:
					b.at(stock["q5_file_seek"], b.observe_seek)
				else:
					b.entries["q5_receive_commands"] = stock["q5_receive_commands"]
					b.at(b.entries["q5_receive_commands"], b.receive)
		require(not b.request)
		b.start(0x5c)
		boards.append(b)
	check(boards, "boot")
	return boards


def serial(boards, line, suffix=b""):
	send(boards, line+b"\n")
	check(boards, line)
	reply = boards[0].uart[-1]
	require(reply == line+b"\nok 0\r\n"+suffix, line, reply)


def panel(boards):
	b, m = boards[0], boards[0].m
	serial(boards, b"M21")
	require(m.read(FILE+MOUNTED, 1))
	serial(boards, b"M20", b"Begin file list\r\nQ5.CFG\r\nPRINT.GCO\r\nEnd file list\r\n")
	serial(boards, b"M23 PRINT.GCO", b" Size:157\r\nFile selected\r\n")
	handle(m, len(DATA), 0, 0)
	serial(boards, b"M24")
	progress(boards, 0, 1)
	for i in range(2):
		foreground(boards, LINES[i])
		progress(boards, i+1, 1)
	serial(boards, b"M21", ERROR)
	serial(boards, b"M20")  # Suppressed by the visible caller during a print.
	serial(boards, b"M25")
	progress(boards, 2, 0)
	serial(boards, b"M27", b"SD printing byte 17/157\r\n")
	require(m.read(STATUS, 1) == 2)
	serial(boards, b"M24")
	foreground(boards, LINES[2])
	progress(boards, 3, 1)
	serial(boards, b"M27", b"SD printing byte 26/157\r\n")
	serial(boards, b"M22")
	require(not m.read(FILE) and not m.read(LOCKS) and not m.read(FILE+MOUNTED, 1))
	require(b.commands == [(21, None), (20, b"1:"), (23, JOB), (24, None), (21, None), (25, None),
		(27, None), (24, None), (27, None), (22, None)])
	require(b.disk.blocks == b.volume.blocks)


def upload(boards, reject_uploads):
	b, m = boards[0], boards[0].m
	# Run the otherwise unreferenced drain entry on a separate frame.
	# Hold the simulated clock until the second receive, as in the drain test.
	for line in SETUP:
		for board in boards:
			board.queue_serial(line)
			board.respond()
			board.run_to_poll(board.resume)
		check(boards, line)
	for board in boards:
		require(board.m.read(MOVES) == 5)
		board.queue_serial(b"M106 S45\nM29\n")
		board.drain(2)
		require(board.passes == [5, 5, 0] and not board.m.read(PENDING, 1))
	check(boards, "drain")
	require(b.records == [0, 1] and not m.read(FILE) and not m.read(WRITING, 1))
	serial(boards, b"M28 TEST.GCO")
	serial(boards, b"M106 S66")
	require(not m.read(FAN, 1) and m.read(POSITION) == 9)
	serial(boards, b"M29")
	require(b.records == [0, 1, 0, 1] and not m.read(FILE) and not m.read(LOCKS))
	serial(boards, b"M32 TEST.GCO")
	require(m.read(FILE) == VOLUME and m.read(FILE+ACTIVE, 1))
	foreground(boards, "play recorded line")
	require(m.read(FAN, 1) == 66 and m.read(FILE+OFFSET) == 9 and len(b.played) == 1)
	foreground(boards, "end")
	require(b.uart[-1] == DONE and not m.read(FILE+ACTIVE, 1))
	serial(boards, b"M30 TEST.GCO")
	require(not m.read(FILE) and not m.read(LOCKS))
	serial(boards, b"M22")
	serial(boards, b"M20", ERROR)
	serial(boards, b"M27", b"Not SD printing\r\n")
	serial(boards, b"M21")
	serial(boards, b"M23 TEST.GCO", ERROR)
	serial(boards, b"M24", ERROR)
	serial(boards, b"M25")
	serial(boards, b"M30 TEST.GCO", ERROR)
	serial(boards, b"M32 TEST.GCO", ERROR)
	serial(boards, b"M28 GONE/F.GCO", ERROR)
	require(m.read(WRITING, 1) == (2 if reject_uploads else 0))
	if reject_uploads:
		serial(boards, b"M106 S9", WRITE_ERROR)
		serial(boards, b"M29", WRITE_ERROR)
		require(m.read(FAN, 1) == 66 and not m.read(WRITING, 1))
	require(not m.read(FILE) and not m.read(LOCKS) and not m.read(FILE+ACTIVE, 1))


def retry(boards, clusters):
	serial(boards, b"M32 PRINT.GCO")
	foreground(boards, "first line")
	for b in boards:
		require(b.m.read(FAN, 1) == 45 and b.m.read(POSITION) == 9)
		fault(b, card(None, clusters=clusters), ())
		require(b.retries == [(0, 0, 0, 512, 512, 5, 0, 1)] and b.seeks == [(FILE, 507)])
		require(b.m.string(SELECTED) == JOB and b.m.read(FAN, 1) == 73 and len(b.played) == 2)
		require(b.m.read(POSITION) == 521 and b.m.read(FILE+OFFSET) == 526)
	check(boards, "retry")
	foreground(boards, "end")
	require(boards[0].uart[-1] == DONE)
	serial(boards, b"M22")


def verify(sections, entries, raw, offsets, clusters=5000, *, reject_uploads=True):
	routes = MappedCommands(raw, offsets)
	with ExitStack() as stack:
		panel(start(routes, sections, entries, card(DATA, clusters=clusters), Services, stack))
	upload(start(routes, sections, entries, Volume(clusters, 1, 2048), RecordService), reject_uploads)
	retry(start(routes, sections, entries, card(OLD, clusters=clusters), RetryService), clusters)
	require(routes.returns.keys() == ROUTES.keys() and routes.returns[0x28ed2] == routes.joins[0x28ed2] == 1)
	require(routes.joins[0x10990] == 1 and routes.joins[0x10602] == 1+int(reject_uploads))
	return {ROUTES[site]: routes.returns[site] for site in ROUTES}
