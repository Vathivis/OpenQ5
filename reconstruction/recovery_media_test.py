"""Trace deletion and replacement of a job before its recovery is confirmed."""
from contextlib import ExitStack

from display_recovery_choice import PROBES, check_targets
from display_recovery_eof_choice import FATS, OK, prompt, quiet, touch
from display_recovery_guard_checked import paused
from display_serial_recovery_held import snapshot
from display_serial_recovery_overlap import CompetingJob, media
from machine import REGS, require
from sd_blocks import LOCKS
from sd_board_job import ControlPanel
from sd_board_resume import FAN, JOB, MOVE
from sd_files import FILE
from sd_main_loop import WRITING
from sd_position import floating
from sd_record_service import MAIN_RECORD, record


REMOVE = b"M30 PRINT.GCO\n"
UPLOAD = b"M28 PRINT.GCO\n"
REPLACEMENT = (b"M106 S40\n", b"G1 X3 Y4 E0.5 F600\n")
END = b"M29\n"
ACK = b"ok 0\r\n"
DECLINED = b"Error:SD request failed\r\n"
DISCARDED = b"Error:SD recording failed\r\n"


class Writer(CompetingJob):
	def connect(self, *args):
		super().connect(*args)
		self.ends = []

	def stop(self, u, pc, width, stage):
		if u.reg_read(REGS[0]) == MAIN_RECORD:
			self.ends.append(record(self.m, MAIN_RECORD, False, pc))
			return
		super().stop(u, pc, width, stage)


def send(b, command, error, state):
	b.send(command)
	require(b.uart[-1] == command+ACK+error, b.uart[-1])
	require(b.m.read(WRITING, 1) == state and not b.m.read(FAN, 1))
	require(not b.answers and not b.seeks and not quiet(b.m))
	check_targets(b, (0, 0))


def exercise(sections, entries, panel, clusters, upload, protect):
	image, vol = media(clusters)
	with ExitStack() as stack:
		b = Writer(sections, entries, bytearray(image), False)
		b.connect(stack, panel, vol, dict(vol.blocks), False)
		b.start(0x55)
		b.check()
		b.observe()
		m = b.m
		window = prompt(b)
		before = snapshot(b)
		recording = (2 if protect else 1) if upload else 0
		send(b, UPLOAD if upload else REMOVE, DECLINED if protect else b"", recording)
		if upload:
			for line in (*REPLACEMENT, END):
				send(b, line, DISCARDED if protect else b"", 0 if line == END else recording)
		require(b.ends == ([0, 0, 1] if upload else []))
		require(prompt(b) == window and not m.read(FILE) and not m.read(LOCKS))
		require(not any(step[0] == "heat" for step in b.trace))
		if protect:
			require(snapshot(b) == before and not b.requests and not b.trace)
			require(b.disk.blocks == vol.blocks and b.opens == PROBES)
		else:
			require(b.requests == [(28 if upload else 30, b"PRINT.GCO")])
			root = b.disk.blocks[vol.root]
			require(root[32:64] == vol.blocks[vol.root][32:64] and b.eeprom == before[0])
			require(b.disk.blocks[vol.data+2] == vol.blocks[vol.data+2])
			if upload:
				require(root[64:75] == b"PRINT   GCO" and int.from_bytes(root[92:96], "little") == sum(map(len, REPLACEMENT)))
				cluster = int.from_bytes(root[90:92], "little")
				require(b.disk.blocks[vol.data+cluster-2].startswith(b"".join(REPLACEMENT)))
			else:
				require(root[64] == 0xe5)
		touch(b, OK)
		require(not b.uart[-1] and b.answers == [JOB])
		if not protect and not upload:
			prompt(b)
			require(not b.seeks and not m.read(FILE) and not m.read(LOCKS))
			require(not any(step[0] == "heat" for step in b.trace))
			check_targets(b, (0, 0))
			return
		offset, move = (5, MOVE) if protect else (len(REPLACEMENT[0]), REPLACEMENT[1])
		require(b.seeks == [(0, 0, 0, 0, 0), (offset, offset+len(move), offset, 0, 1)], b.seeks)
		last = b.trace.index(("return", "resume_print", 0, 0))
		require(not any(step[0] == "heat" for step in b.trace[:last]))
		require(b.trace[last+1:] == [("heat", "bed", floating(65)), ("heat", "tool", floating(200)),
			("heat", "display", floating(200))])
		check_targets(b, (200, 65))
		if protect:
			paused(b)
			require(b.disk.blocks == vol.blocks)
		b.check()


def verify(sections, entries, *, protect):
	panel = ControlPanel(sections, entries)
	for clusters in FATS:
		for upload in (False, True):
			exercise(sections, entries, panel, clusters, upload, protect)
	if protect:
		return dict(refused_delete=3, refused_record=3, discarded=9, original=6)
	return dict(deleted=3, replaced=3, missing=3, mixed_recovery=3)
