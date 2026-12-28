"""An upload rejected while printing may discard only its own serial data."""
from machine import REGS, require
from receiver import LENGTH as USED
from sd_blocks import LOCKS, VOLUME
from sd_board_complete import foreground
from sd_board_resume import FAN
from sd_board_swap import card
from sd_command_service import CARD_COMMAND
from sd_files import FILE, POSITION
from sd_main_loop import WRITING
from sd_position import ACTIVE, OFFSET
from sd_provider_drain import RecordService
from sd_provider_record_errors import ERROR
from sd_reopen import STATUS
from sd_scan import LINE, PENDING, SLOT

DISCARD = 2
FAILED = b"Error:SD request failed\r\n"
LINES = (b"M28 G.GCO", b"M106 S39", b"M29", b"M106 S66", b"M114")


class Overlap(RecordService):
	def stop(self, u, pc, width, stage):
		if u.reg_read(REGS[0]) == CARD_COMMAND and self.m.read(SLOT+89, 1):
			# The normal recording fixture accepts serial requests only.
			# This first M28 comes from the already open print file.
			request = u.reg_read(REGS[1])
			require(self.m.read(request) == FILE and self.m.read(request+12) == 28)
			require(self.m.string(LINE) == LINES[0])
			return
		super().stop(u, pc, width, stage)

	def finish(self, u, pc, width, unused):
		m = self.m
		if not m.read(SLOT+89, 1) or not m.read(WRITING, 1):
			return super().finish(u, pc, width, unused)
		require(m.read(WRITING, 1) == DISCARD and m.read(SLOT+89, 1) == 1)
		require(u.reg_read(REGS[0]) == SLOT and m.read(PENDING, 1) == 1 and not m.read(USED, 1))
		self.played.append((m.string(LINE), bytes(u.mem_read(SLOT, 92))))


def verify(sections, entries):
	data = b"\n".join(LINES)+b"\n"
	volume = card(data)
	b = Overlap(sections, entries, bytes(2048), False)
	b.attach(volume, 2, volume.blocks, False)
	b.start(0x5c)
	m = b.m
	b.send(b"M32 PRINT.GCO\n")

	def state(consumed, recording, fan, dispatched):
		position = sum(len(line)+1 for line in LINES[:consumed])
		require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.read(LOCKS+10, 2) == 1)
		require(m.read(FILE+ACTIVE, 1) == m.read(STATUS, 1) == 1)
		require(m.read(POSITION) == m.read(FILE+OFFSET) == position)
		require([record[0] for record in b.played] == list(LINES[:consumed]))
		require(m.read(WRITING, 1) == recording and m.read(FAN, 1) == fan)
		require(b.visits["q5_dispatch_command"] == dispatched and not b.visits["q5_file_write"])
		require(b.disk.blocks == volume.blocks)

	state(0, 0, 0, 1)
	foreground([b], "file M28")
	state(1, 0, 0, 2)
	require(b.uart[-1] == FAILED)
	b.queue_serial(b"M28 PRINT.GCO\nM106 S77\n")
	for index, message in enumerate((FAILED, ERROR)):
		foreground([b], "serial upload")
		state(1, DISCARD, 0, 3)
		require(b.uart[-1].endswith(message) and b.records == [0]*index)
	for i, fan in enumerate((39, 39, 66), 2):
		# The middle line is M29 from the job. It must not end the
		# discard state or release the active file.
		foreground([b], LINES[i-1])
		state(i, DISCARD, fan, i+2)
		require(b.records == [0])
	b.send(b"M29\n")
	state(4, 0, 66, 6)
	require(b.records == [0, 1] and b.uart[-1].endswith(ERROR))
	b.send(b"M106 S32\n")
	state(4, 0, 32, 7)
	foreground([b], LINES[-1])
	state(5, 0, 32, 8)
	foreground([b], "EOF")
	# The mapped EOF handler leaves the descriptor selected until M22.
	require(not m.read(FILE+ACTIVE, 1) and not m.read(STATUS, 1))
	require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.read(POSITION) == len(data))
	b.send(b"M22\n")
	require(not m.read(FILE) and not m.read(LOCKS) and not m.read(WRITING, 1))
	require(b.disk.blocks == volume.blocks and b.records == [0, 1])
	b.check()
	return dict(job_lines=len(LINES), rejected=2, ignored=1, serial_ends=1)
