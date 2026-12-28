"""Run drain and foreground recording against the same linked writer."""
from collections import Counter

from board_link import TIM2, TIM4
from machine import REGS, require
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import BUFFER, DONE, call, scratch
from sd_board_capture import snapshot
from sd_board_capture_drain import FIRST, DrainBoard, interrupted, no_motion, normal
from sd_board_capture_replay import open_job
from sd_board_complete import foreground
from sd_board_mount import Volume
from sd_board_resume import DONE as COMPLETE, FAN
from sd_files import FILE, POSITION
from sd_main_loop import WRITING
from sd_position import ACTIVE, OFFSET
from sd_provider_paths import ServiceBoard
from sd_record_service import DRAIN_RECORD, MAIN_RECORD, record
from sd_scan import DEBUG

TEST = b"1:/TEST.GCO"


class RecordService(ServiceBoard):
	receive = DrainBoard.receive
	drain = DrainBoard.drain

	def attach(self, *args):
		super().attach(*args)
		self.request = False
		self.in_drain = False
		self.at(self.entries["q5_receive_commands"], self.receive)

	def stop(self, u, pc, width, stage):
		site = u.reg_read(REGS[0])
		if site not in (MAIN_RECORD, DRAIN_RECORD):
			return super().stop(u, pc, width, stage)
		require(self.in_drain == (site == DRAIN_RECORD))
		self.samples.append(snapshot(self.m, site))
		self.records.append(record(self.m, site, False, pc))
		# Let the linked C writer run.


def boot(sections, entries, volume, blocks=None):
	b = RecordService(sections, entries, bytes(2048), False)
	b.attach(volume, 2, volume.blocks if blocks is None else blocks, False)
	b.start(0x5c)
	b.check()
	b.m.write(DEBUG, 1, 1)
	return b


def readback(b, path, lines):
	# A fresh board reads the exact bytes with the application file API.
	data = b"".join(line+b"\n" for line in lines)
	m = open_job([b], path, 1)
	with scratch([b]):
		require(m.read(FILE+12) == len(data))
		m.write(BUFFER, b"\xcd"*(len(data)+1))
		call([b], 0, "file_read", FILE, BUFFER, len(data)+1, DONE)
		require(m.read(DONE) == m.read(POSITION) == len(data))
		require(bytes(b.u.mem_read(BUFFER, len(data)+1)) == data+b"\xcd")
		call([b], 0, "file_close", FILE)
	require(not m.read(FILE) and not m.read(LOCKS))
	return len(data)


def replay(b, path, lines):
	m = b.m
	b.send(b"M32 "+path[3:]+b"\n")
	require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.read(FILE+ACTIVE, 1) == 1)
	require(not m.read(FILE+OFFSET) and not m.read(POSITION) and not m.read(FAN, 1))
	position = 0
	for i, line in enumerate(lines):
		foreground([b], line)
		position += len(line)+1
		require(m.read(FILE+OFFSET) == m.read(POSITION) == position)
		require(len(b.played) == i+1 and b.played[-1][0] == line and b.played[-1][1][89] == 1)
		require(not b.records and not m.read(WRITING, 1))
	foreground([b], "end of recorded file")
	require(b.uart[-1] == COMPLETE and not m.read(FILE+ACTIVE, 1))
	require(m.read(FAN, 1) == {0: 0, 1: 32, 3: 33}[len(lines)])
	require(m.read(FILE) == m.read(LOCKS) == VOLUME)
	b.send(b"M30 "+path[3:]+b"\n")
	require(b"Error:" not in b.uart[-1] and not m.read(FILE) and not m.read(LOCKS))
	b.send(b"M32 "+path[3:]+b"\n")
	require(b"Error:SD request failed\r\n" in b.uart[-1] and not m.read(FILE+ACTIVE, 1))
	require(not m.read(FILE) and not m.read(LOCKS) and len(b.played) == len(lines))
	require(b.requests == [(code, path[3:]) for code in (32, 30, 32)])
	b.check()


def exercise(sections, entries, clusters, release):
	volume = Volume(clusters, 1, 2048)
	b = boot(sections, entries, volume)
	if release is None:
		# A consumed M110 ends the final pass. Main then receives M29.
		interrupted([b])
		path, lines = TEST, [b"M106 S32"]
	elif not release:
		# Without motion the drain must leave every byte for main.
		no_motion([b])
		path, lines = b"1:/IDLE.GCO", []
	else:
		# Release on the first receive, just before M29, or on the last
		# empty receive. Reuse the stock comparison's full expectations.
		normal([b], release)
		path, lines = TEST, [FIRST, b"M106 S33", b"M117 Status message"]
	m = b.m
	require(b.visits["q5_drain_commands"] == 1 and not m.read(WRITING, 1))
	require(not m.read(FILE) and not m.read(LOCKS) and not b.played)
	require(b.opens[-1] == (path, 10))
	requests = [s for s in b.samples if s.where in (DRAIN_RECORD, MAIN_RECORD)]
	require([s.line for s in requests[:-1]] == lines and requests[-1].line.startswith(b"M29"))
	require(b.records == [0]*len(lines)+[1])
	b.check()
	next_board = boot(sections, entries, volume, dict(b.disk.blocks))
	size = readback(next_board, path, lines)
	replay(next_board, path, lines)
	return dict(boots=2, passes=len(b.passes), bytes_read=size, replayed=len(lines),
		drain=sum(s.where == DRAIN_RECORD for s in requests), main=sum(s.where == MAIN_RECORD for s in requests),
		timer2=b.clock.count[TIM2], timer4=b.clock.count[TIM4], sdio=len(b.served)+len(next_board.served))


def verify(sections, entries):
	total = Counter()
	for clusters in (1000, 5000, 90000):
		for release in (0, 1, 4, 7, None):
			total.update(exercise(sections, entries, clusters, release))
	return dict(total)
