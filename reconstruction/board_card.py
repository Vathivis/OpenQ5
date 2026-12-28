"""Send serial SD commands with supplied replies at each missing service."""
from pathlib import Path

import board_link as bl
from machine import FLASH, REGS, difference, require
from sd_command_service import CARD_COMMAND, SITES, SELECTED, request, resume
from sd_main_loop import SCANS, WRITING
from sd_record_service import MAIN_RECORD, record
from sd_scan import PENDING


class CardBoard(bl.Board):
	def __init__(self, *args):
		super().__init__(*args)
		self.requests = []
		self.records = []
		if self.original:
			for code, pc in SITES.items():
				self.at(FLASH+pc, self.command, code)
			for pc in SCANS[1:]:
				self.at(FLASH+pc, self.record)

	def command(self, u, pc, size, code):
		number, name = request(self.m, code)
		self.requests.append((number, name))
		if number == 28:
			self.m.write(WRITING, 1, 1)
		resume(self.m, pc, self.original)

	def record(self, u, pc, size, unused):
		end = record(self.m, MAIN_RECORD, self.original, pc)
		self.records.append(end)
		if end:
			self.m.write(WRITING, 0, 1)
		resume(self.m, pc, self.original)

	def stop(self, u, pc, size, stage):
		if not self.original:
			site = u.reg_read(REGS[0])
			if site == CARD_COMMAND:
				return self.command(u, pc, size, None)
			if site == MAIN_RECORD:
				return self.record(u, pc, size, None)
		super().stop(u, pc, size, stage)


COMMANDS = (b"M20", b"M21", b"M20 FOLDER", b"M23 JOB.GCO", b"M24", b"M25",
	b"M27", b"M28 SAVED.GCO", b"G1 X3 F1200", b"M106 S54", b"M29", b"M30 TEST.GCO",
	b"M32 NEXT.GCO", b"M22", b"M114")

REFERENCE = Path(__file__).with_name("card_reference.tsv")
EXPECTED = [
	(20, b"1:"), (21, None), (20, b"1:"), (23, b"1:/JOB.GCO"), (24, None), (25, None),
	(27, None), (28, b"SAVED.GCO"), (30, b"TEST.GCO"), (32, b"NEXT.GCO"), (22, None),
]


def verify(sections, entries, raw=None, offsets=None, update=False, *, driver=CardBoard):
	require(not update or raw is not None, "A stock comparison is required to record command replies")
	candidate = driver(sections, entries, bytes(2048), True)
	boards = [candidate]
	if raw is not None:
		stock = {key: FLASH+off for key, off in offsets.items()}
		boards.insert(0, CardBoard(None, stock, bytes(2048), True, raw))
	rows = ["Input\tState and events (SHA-256)"]

	def check(label):
		bl.compare(boards, label)
		rows.append(f"{label}\t{bl.fingerprint(boards[0])}")

	for board in boards:
		board.start(0x5a)
	check("reset")
	for line in COMMANDS:
		for board in boards:
			board.send(line+b"\n")
		check(line.decode())
		require(not candidate.m.read(PENDING, 1))
	require(candidate.requests == EXPECTED and candidate.records == [0, 0, 1])
	require(candidate.m.string(SELECTED) == b"1:/JOB.GCO" and not candidate.m.read(WRITING, 1))
	# Both G1 and M106 went to the recording boundary instead of dispatch.
	require(not candidate.m.read(0x2000202a, 1) and b"X:0.00 Y:0.00 Z:0.000" in candidate.uart[-1])

	# The serial receiver treats a colon as a separator. Check what
	# actually reaches M23 before the rest of the line is consumed.
	line = b"M23 1:/PET.GCO\n"
	for board in boards:
		board.queue_serial(line)
	for step, remaining in enumerate((len(b"/PET.GCO\n"), 0)):
		for board in boards:
			if step:
				board.m.events.clear()
			board.respond()
			board.run_to_poll(board.resume)
			board.advance()
			queue = board.m.read(bl.CONSOLE+16)
			require((board.m.read(queue+96)-board.m.read(queue+100)) % 96 == remaining)
			require(board.requests == EXPECTED+[(23, b"1:/1")] and board.m.string(SELECTED) == b"1:/1")
		check(("M23 1:/PET.GCO", "remaining bytes")[step])
	if update:
		REFERENCE.write_text("\n".join(rows)+"\n", encoding="utf-8", newline="\n")
	else:
		saved = REFERENCE.read_text(encoding="utf-8").splitlines()
		require(rows == saved, "Card command results changed", difference(saved, rows))
	return dict(starts=1, commands=len(COMMANDS)+1, visits=candidate.visits, interrupts=candidate.interrupts,
		boundaries=boards[0].m.boundary_hits)
