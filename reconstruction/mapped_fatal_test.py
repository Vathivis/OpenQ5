"""Check the Q5 fatal caller with an actual linked OpenQ5 abort operation."""
from machine import REGS, require
from mapped_jobs import FATAL, MappedJobs
from sd_blocks import LOCKS, VOLUME
from sd_board_complete import foreground
from sd_board_mount import compare, send
from sd_board_retry_queue import enqueue
from sd_board_swap import card
from sd_files import FILE
from sd_position import ACTIVE, OFFSET
from sd_provider_paths import ServiceBoard
from sd_reopen import STATUS
from thermal_board_test import bits, link
from thermal_provider_fatal import HEIGHT, MESSAGE, MOTOR, REPLY, TRIGGER
from thermal_tune_boundary import sets


class FatalBoard(ServiceBoard):
	def stop(self, u, pc, width, stage):
		if u.reg_read(REGS[0]) == FATAL:
			# Observe the compiled dispatcher. Do not supply a result.
			require(u.reg_read(REGS[1]) == FILE and self.m.read(MESSAGE))
			return
		super().stop(u, pc, width, stage)


def verify(sections, entries, raw, offsets):
	mapped = MappedJobs(raw, offsets)
	for paused in (False, True):
		boards = []
		for original in (True, False):
			b = FatalBoard(sections, dict(entries), bytes(2048), False)
			v = card((b"M105\n" if paused else TRIGGER)+b"M105\n")
			b.attach(v, 2, dict(v.blocks), False)
			b.request = False
			if original:
				mapped.attach(b.m, b.entries, (FATAL,), callers=("q5_fatal_stop",))
			b.start(0x5c)
			boards.append(b)
		send(boards, b"M206 T3 P153 X15\n")
		send(boards, b"M32 PRINT.GCO\n")
		for b in boards:
			require(b.m.read(HEIGHT) == bits(15) and b.m.read(MOTOR, 1) & 1)
			require(b.m.read(FILE) == VOLUME and b.m.read(FILE+ACTIVE, 1))
		before = mapped.calls[FATAL]
		if paused:
			enqueue(boards, 1014)
			foreground(boards, "UI pause")
			foreground(boards, "commit pause")
			send(boards, TRIGGER)
		else:
			foreground(boards, "fatal line from file")
		compare(boards, "fatal caller")
		require(mapped.calls[FATAL] == before+int(not paused))
		for b in boards:
			m = b.m
			require(m.read(MESSAGE) and b.uart[-1].endswith(REPLY))
			require(m.read(FILE) == m.read(LOCKS) == (VOLUME if paused else 0))
			require(m.read(FILE+OFFSET) == (5 if paused else len(TRIGGER)))
			require(not m.read(FILE+ACTIVE, 1) and m.read(STATUS, 1) == (2 if paused else 0))
			require(not sets(m) and not any(link.pulses(m.events)) and b.disk.blocks == b.volume.blocks)
			b.check()
		send(boards, b"M999\n")
		require(all(not b.m.read(MESSAGE) and not b.m.read(FILE+ACTIVE, 1) for b in boards))
	return dict(starts=4, pairs=2, calls=mapped.calls[FATAL])
