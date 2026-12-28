"""Replay a deliberate line format with the mapped FAT writer, reader and dispatch."""
from collections import Counter
from struct import unpack_from

from machine import REGS, require
from receiver import LAST, NUMBER, LENGTH as USED
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import BUFFER, DONE, HANDLE, SOURCE, call, scratch
from sd_board_capture import CaptureBoard, FINISH, compare, feed, line, numbered, quiet
from sd_board_complete import foreground
from sd_board_job import CURSOR, HISTORY, LENGTH, history
from sd_board_mount import Volume, models
from sd_board_multi import MultiBoard, mount
from sd_board_resume import DONE as COMPLETE, FAN, JOB
from sd_command_service import SELECTED
from sd_files import FILE, POSITION
from sd_main_loop import WRITING
from sd_position import ACTIVE, OFFSET, RECORD
from sd_record_service import MAIN_RECORD
from sd_scan import DEBUG, LINE, PENDING, SLOT


class ReplayBoard(CaptureBoard, MultiBoard):
	def __init__(self, *args):
		super().__init__(*args)
		self.played = []

	def finish(self, u, pc, width, unused):
		if not self.m.read(SLOT+89, 1):
			return super().finish(u, pc, width, unused)
		m = self.m
		require(u.reg_read(REGS[0]) == SLOT and m.read(PENDING, 1) == 1)
		require(not m.read(USED, 1) and not m.read(WRITING, 1))
		self.played.append((m.string(LINE), bytes(u.mem_read(SLOT, 92))))


def command(boards, code):
	data = b"M%d " % code+JOB[3:]
	s, _ = line(boards, data+b"\n", data, 0x8002, JOB[3:], command=True)
	require(boards[0].requests[-1] == (code, s.text))
	return b"1:/"+s.text


def open_job(boards, path, mode):
	with scratch(boards):
		for b in boards:
			b.m.write(SOURCE, path+b"\0")
		m = call(boards, 0, "file_open", FILE, SOURCE, mode)
		require(m.read(FILE) == m.read(LOCKS) == VOLUME and not m.read(POSITION))
		require(m.read(LOCKS+10, 2) == (0x100 if mode == 10 else 1))
		return m


def write_line(boards, data, expected, size):
	if len(data) >= 95:
		quiet(boards, data[:64], length=64)
		data = data[64:]
	samples, uart = feed(boards, data+b"\n")
	require([s.where for s in samples] == [MAIN_RECORD, FINISH], expected, uart)
	s = samples[0]
	require(s.line == expected and s.writing and not boards[0].records[-1])
	# This is a chosen serialization. At the next poll, use a separate
	# application frame to append the bytes up to the first NUL and one LF.
	chunk = s.line+b"\n"
	with scratch(boards):
		for b in boards:
			b.m.write(BUFFER, chunk)
		m = call(boards, 0, "file_write", FILE, BUFFER, len(chunk), DONE)
		require(m.read(DONE) == len(chunk) and m.read(POSITION) == m.read(FILE+12) == size+len(chunk))
		require(not m.read(FAN, 1) and not m.read(FILE+OFFSET))
	return s


def upload(boards, save):
	"""Send identical serial bytes to the supplied and linked writers."""
	quiet(boards, b";not stored\n")
	quiet(boards, b"N7 M110\n", b"ok\r\n")
	quiet(boards, b"N8 g1 F600*0\n", b"Resend:8\r\nok\r\n")
	num = numbered(b"N8 g1 F600")
	lines = [
		(num, num),
		(b"N9 M117 Status as text*0", b"N9 M117 Status as text"),
		(b"M106 S45 (note) Z10", b"M106 S45 (note) Z10"),
		(b"G1 F88%X9", b"G1 F88%X9"),
		(b"M117 ready;comment: M29", b"M117 ready"),
		(b"M106 S73".ljust(95), b"M106 S73".ljust(95)),
	]
	for i in range(5):
		data = b"M117 panel %d " % i+bytes([65+i])*54
		lines.append((data, data))
	lines.extend(((b"M106 S84", b"M106 S84"), (b"M114", b"M114")))
	saved = []
	size = 0
	for data, expected in lines:
		s = save(boards, data, expected, size)
		saved.append(s)
		size += len(s.line)+1
		if s.line == num:
			quiet(boards, num+b"\n", b"skip 8\r\nok\r\n")
	require(512 < size < HANDLE-BUFFER)
	line(boards, b"M29\n", b"M29", 0x8002, b"", end=True)
	require(boards[0].records == [0]*len(saved)+[1])
	return saved


def record(boards):
	m = open_job(boards, command(boards, 28), 10)
	require(not m.read(FILE+12))
	saved = upload(boards, write_line)
	require(m.read(LAST) == 9 and not m.read(WRITING, 1) and m.read(FILE) == VOLUME)
	with scratch(boards):
		call(boards, 0, "file_close", FILE)
		require(not m.read(FILE) and not m.read(LOCKS))
	return saved


def readback(boards, path, content):
	m = open_job(boards, path, 1)
	require(m.read(FILE+12) == len(content))
	with scratch(boards):
		for b in boards:
			b.m.write(BUFFER, b"\xcd"*(len(content)+1))
		call(boards, 0, "file_read", FILE, BUFFER, len(content)+1, DONE)
		require(m.read(DONE) == m.read(POSITION) == len(content))
		require(m.cpu.mem_read(BUFFER, len(content)+1) == content+b"\xcd")
		call(boards, 0, "file_seek", FILE, 0)
		require(not m.read(POSITION))
	for b in boards:
		# Explicit positive M32 inputs. A file open does not set these fields.
		b.m.write(SELECTED, path+b"\0")
		b.m.write(LENGTH, len(content))
		b.m.write(FILE+OFFSET, 0)
		b.m.write(CURSOR, HISTORY)
		b.m.write(FILE+ACTIVE, 1, 1)
	compare(boards, "playback inputs")


def replay(boards, saved):
	m = boards[0].m
	offset, fan, number = 0, 0, 0
	moves = []
	for i, s in enumerate(saved):
		foreground(boards, s.line)
		offset += len(s.line)+1
		# At 95 bytes the file receiver publishes before reading the LF.
		position = offset-int(len(s.line) == 95)
		require(m.read(POSITION) == m.read(FILE+OFFSET) == position, i, position, m.read(POSITION))
		require(not m.read(PENDING, 1) and m.read(FILE+ACTIVE, 1) == 1)
		if s.fields & 1:
			number = s.number
		if s.fields & 4:
			moves.append(position)
		if s.fields & 0x400:
			fan = unpack_from("<i", s.slot, 32)[0]
		for b in boards:
			require(len(b.played) == i+1 and b.played == boards[0].played)
			raw, slot = b.played[i]
			require(raw == s.line and slot[89] == 1 and slot[:4] == s.slot[:4])
			# Only fields used by this line have specified values.
			for flag, start, width in ((1, 4, 2), (2, 6, 2), (4, 8, 2), (256, 28, 4), (0x400, 32, 4), (0x8000, 84, 4)):
				if s.fields & flag:
					require(slot[start:start+width] == s.slot[start:start+width])
			require(not b.m.read(LAST) and b.m.read(NUMBER) == number and b.m.read(FAN, 1) == fan)
			require(b.uart[-1].count(b"Echo:") == 1 and b"ok " not in b.uart[-1])
			history(b.m, moves)
			b.check()
	require(fan == 84 and number == 9 and len(moves) == 2 and b"X:0.00 Y:0.00 Z:0.000" in boards[0].uart[-1])
	foreground(boards, "replay EOF")
	require(boards[0].uart[-1] == COMPLETE and not m.read(FILE+ACTIVE, 1))
	require(m.read(RECORD, 1) == boards[0].eeprom[0x44c] == 0xa9)
	require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.read(LOCKS+10, 2) == 1)


def erase(boards):
	path = command(boards, 30)
	with scratch(boards):
		for b in boards:
			b.m.write(SOURCE, path+b"\0")
		m = call(boards, 16, "fat_unlink", SOURCE)
		require(m.read(FILE) == VOLUME)
		call(boards, 0, "file_close", FILE)
		call(boards, 0, "fat_unlink", SOURCE)
		call(boards, 4, "file_open", HANDLE, SOURCE, 1)
		require(not m.read(FILE) and not m.read(LOCKS))


def exercise(systems, volume, kind):
	first = mount(systems, volume, kind, False, cls=ReplayBoard)
	for b in first:
		b.m.write(DEBUG, 1, 1)
	saved = record(first)
	content = b"".join(s.line+b"\n" for s in saved)
	second = mount(systems, volume, kind, False, first, ReplayBoard)
	for b in second:
		require(not b.m.read(LAST) and not b.m.read(NUMBER) and not b.played)
		b.m.write(DEBUG, 1, 1)
	readback(second, command(second, 32), content)
	replay(second, saved)
	erase(second)
	a, b = first[-1], second[-1]
	require(a.visits["q5_dispatch_command"] == 1 and b.visits["q5_dispatch_command"] == len(saved)+2)
	commands = a.visits["q5_finish_command"] + b.visits["q5_finish_command"] - len(b.played)
	return dict(resets=2, commands=commands, records=len(saved), replayed=len(b.played), bytes_saved=len(content),
		serial_bytes=a.interrupts["usart3_irq"]+b.interrupts["usart3_irq"],
		probes=a.probes+b.probes, sdio=len(a.served)+len(b.served))


def verify(sections, entries, raw=None, offsets=None):
	total = Counter()
	systems = list(models(sections, entries, raw, offsets))
	for clusters, kind in ((1000, 0), (5000, 2), (90000, 2)):
		total.update(exercise(systems, Volume(clusters, 1, 2048), kind))
	return dict(total)
