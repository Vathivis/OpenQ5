"""Follow the path used by the independent application for serial selections."""
import build
from machine import REGS, require
from provider_test import LinkedResponses
from sd_blocks import LOCKS, VOLUME, VOLUMES
from sd_board_capture import feed, snapshot
from sd_board_capture_paths import idle, post
from sd_board_capture_replay import ReplayBoard
from sd_board_complete import foreground
from sd_board_job import CURSOR, HISTORY, LENGTH
from sd_board_resume import DONE, FAN, JOB
from sd_board_swap import card
from sd_selection_cases import JOBS, OTHER, media
from sd_command_service import CARD_COMMAND, SELECTED, request
from sd_files import FILE, POSITION
from sd_position import ACTIVE, OFFSET
from sd_reopen import STATUS
from sd_scan import DEBUG
from transfer_buffer import frame
from transfer_update import wire


class ServiceBoard(LinkedResponses, ReplayBoard):
	executable = "application_services.elf"

	def observe_seek(self, u, pc, width, unused):
		self.seeks.append((u.reg_read(REGS[0]), u.reg_read(REGS[1])))

	def configuration(self):
		require(not self.delta and self.m.read(0x2000a44c, 1) != 3)

	def stop(self, u, pc, width, stage):
		if u.reg_read(REGS[0]) == CARD_COMMAND:
			self.samples.append(snapshot(self.m, CARD_COMMAND))
			self.requests.append(request(self.m))
			return
		super().stop(u, pc, width, stage)


def boot(sections, entries, volume):
	b = ServiceBoard(sections, entries, bytes(2048), False)
	b.attach(volume, 2, volume.blocks, False)
	b.request = False
	b.seeks = []
	b.at(entries["q5_file_seek"], b.observe_seek)
	b.start(0x5c)
	b.check()
	require(b.m.read(VOLUMES+4) == VOLUME and b.m.read(VOLUME, 1) == volume.fat)
	require(not b.m.read(LOCKS) and b.disk.blocks == volume.blocks)
	b.m.write(DEBUG, 1, 1)
	return [b]


def link(archive, owners):
	sections, entries, imports = build.link_test(archive, owners, application=True, provider=build.SERVICE_MAIN)
	require(not imports and entries.keys() == owners.keys())
	return sections, entries


def running(b, position, active):
	m = b.m
	require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.read(LOCKS+10, 2) == 1)
	require(m.read(FILE+ACTIVE, 1) == m.read(STATUS, 1) == active)
	require(m.read(FILE+OFFSET) == m.read(POSITION) == position)
	require(m.read(FILE+12) == m.read(LENGTH) == len(JOBS[0]))
	require(m.read(CURSOR) == HISTORY)
	b.check()


def reselection(sections, entries, clusters, code, crc):
	boards = boot(sections, entries, media(clusters))
	b, = boards
	m = b.m
	b.send(b"M32 PRINT.GCO\n")
	require(b.requests == [(32, JOB[3:])] and b.opens[-1] == (JOB, 1) and m.string(SELECTED) == JOB)
	running(b, 0, 1)
	foreground(boards, "first line")
	running(b, 9, 1)
	require(m.read(FAN, 1) == 45 and len(b.played) == 1)
	opens = len(b.opens)
	if code:
		b.send(b"M%d SECOND.GCO\n" % code)
		require(b.requests[-1] == (code, OTHER if code == 23 else OTHER[3:]))
		require(b"Error:SD request failed" in b.uart[-1] and len(b.opens) == opens)
		running(b, 9, 1)
	path = m.string(SELECTED)
	if crc:
		b.failure = len(b.served)
		b.fault = 2
	foreground(boards, "first line of the next cluster")
	running(b, 521, 1)
	if crc:
		require(b.disk.transfers[b.failure] == (False, b.volume.first, 1, True))
		require(b.served[b.failure] == 2 and b.seeks == [(FILE, 512)])
		require(b.opens[opens:] == [(path, 1)])
	else:
		require(len(b.opens) == opens and not b.seeks)
	expected = 67 if crc and path == OTHER else 75
	require(m.read(FAN, 1) == expected and b.played[-1][0] == b"M106 S%d" % expected)
	foreground(boards, "M114")
	running(b, 526, 1)
	foreground(boards, "EOF")
	running(b, 526, 0)
	require(b.uart[-1] == DONE and len(b.played) == 3)
	b.send(b"M22\n")
	require(not m.read(FILE) and not m.read(LOCKS) and not m.read(VOLUMES+4))
	require(b.disk.blocks == b.volume.blocks)
	return path, expected, len(b.served)


def auxiliary(sections, entries):
	boards = boot(sections, entries, card(b"M106 S45\nM114\n"))
	b, = boards
	m = b.m
	b.send(b"M114\n")
	idle(boards)
	results = []
	for name in (JOB, JOB[3:]):
		data = b"M32 "+name+b"\n"
		post(boards, data, data)
		samples, uart = feed(boards, b"")
		require(not uart and len(samples) == 2 and samples[0].text == name and b.requests[-1] == (32, name))
		require(wire(m).startswith(frame(2, b"ok 0\n")))
		path, mode = b.opens[-1]
		require(mode == 1)
		results.append(path)
		if path != JOB:
			require(not m.read(FILE) and not m.read(FILE+ACTIVE, 1) and not m.read(LOCKS))
			require(frame(2, b"Error:SD request failed\n") in wire(m))
			continue
		require(m.read(FILE+ACTIVE, 1) == 1 and not m.read(POSITION) and not m.read(FILE+OFFSET))
		for p in (9, 14, 14):
			foreground(boards, p)
			require(m.read(FILE+OFFSET) == m.read(POSITION) == p)
		require(m.read(FAN, 1) == 45 and not m.read(FILE+ACTIVE, 1))
		require(wire(m) == frame(2, b"Done printing file\n")+frame(2, b"mks Done\n"))
	b.check()
	return results


def exercise(sections, entries):
	# Report both path problems in the same run if the service has either one.
	errors = []
	paths = auxiliary(sections, entries)
	if paths != [JOB, JOB]:
		errors.append(("auxiliary M32 opened", paths))
	count = interrupts = 0
	for clusters in (1000, 5000, 90000):
		for code, crc in ((0, True), (32, True), (23, False), (23, True)):
			path, fan, n = reselection(sections, entries, clusters, code, crc)
			if (path, fan) != (JOB, 75):
				errors.append((clusters, code, crc, path, fan))
			count += 1
			interrupts += n
	require(not errors, "Path changed or gained a second drive", errors)
	return dict(resets=count+1, auxiliary=len(paths), selections=count, selection_irqs=interrupts)


def verify(archive, owners):
	return exercise(*link(archive, owners))
