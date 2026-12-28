"""Stop a genuine multiple-block job with a failed CMD12 after DMA moved the data."""
from itertools import product
from random import Random

from machine import require
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import DONE, HANDLE, call, scratch
from sd_board_mount import Volume, models, send
from sd_board_multi import PAYLOAD, MultiBoard, close, exchange, mount, opened
from sd_card import COMPLETE, ERROR
from sd_power import OK

# Command CRC, timeout, both together, wrong response index, R1 bit 3.
FAILURES = ((1, 12, 0x900, 1), (4, 12, 0x900, 3), (5, 12, 0x900, 3),
	(OK, 13, 0x900, 16), (OK, 12, 0x908, 8))
LENGTH = 7*512+73


class StopBoard(MultiBoard):
	failed_stop = None

	def stop_reply(self, write, sector, count):
		if self.failed_stop == len(self.stops):
			self.failed_stop = None
			return self.reply
		return super().stop_reply(write, sector, count)


def responses(boards, number, failure):
	for b in boards:
		require(b.failed_stop is None)
		b.failed_stop = len(b.stops)+number
		b.reply = failure


def hardware(boards, sector, data):
	# Send the same bytes on writes so that the later file starts unchanged.
	for b in boards:
		b.m.write(PAYLOAD, data)
	for write, failure in product((False, True), FAILURES):
		operation = "write" if write else "read"
		code = failure[-1]
		responses(boards, 0, failure)
		call(boards, code, "sd_"+operation+"_blocks", PAYLOAD, sector, 4)
		responses(boards, 0, failure)
		call(boards, 4 if write else 1, "disk_"+operation, 1, PAYLOAD, sector, 4)
		for b in boards:
			require(b.failed_stop is None and b.stops[-2:] == [(write, sector, 4, code)]*2)
			require(b.m.read(ERROR, 1) == code and b.m.read(COMPLETE, 1) == 1)
			require(b.u.mem_read(PAYLOAD, len(data)) == data)


def read_back(boards, data):
	m = opened(boards, 1)
	require(m.read(HANDLE+12) == len(data))
	for b in boards:
		b.m.write(PAYLOAD, b"\xcd"*(len(data)+4))
	call(boards, 0, "file_read", HANDLE, PAYLOAD, len(data)+4, DONE)
	for b in boards:
		require(b.m.read(DONE) == b.m.read(HANDLE+8) == len(data))
		require(b.u.mem_read(PAYLOAD, len(data)+4) == data+b"\xcd"*4)
		require(not b.m.read(ERROR, 1))
	close(boards)


def latched(boards, operation, position):
	# A second call clears the byte count without touching any card register.
	start = len(boards[0].disk.transfers)
	m = call(boards, 2, operation, HANDLE, PAYLOAD, 512, DONE)
	require(not m.read(DONE) and m.read(HANDLE+8) == position)
	call(boards, 2, "file_seek", HANDLE, 0)
	require(m.read(HANDLE+8) == position and m.read(LOCKS) == VOLUME)
	close(boards)
	for b in boards:
		require(len(b.disk.transfers) == start)


def faulty_file(boards, sector, data, write, number, failure, rng):
	m = opened(boards, 3 if write else 1)
	require(m.read(HANDLE+12) == LENGTH)
	incoming = rng.randbytes(LENGTH) if write else b"\x7e"*LENGTH
	for b in boards:
		b.m.write(PAYLOAD, incoming+b"\xcd"*4)
	responses(boards, number, failure)
	operation = "file_write" if write else "file_read"
	call(boards, 1, operation, HANDLE, PAYLOAD, LENGTH, DONE)
	position = number*2048
	changed = 7*512 if number else 4*512
	visible = incoming if write else data[:changed]+incoming[changed:]
	for b in boards:
		require(b.failed_stop is None)
		require(b.stops[-1] == (write, sector+4*number, 4-number, failure[-1]))
		require(b.m.read(ERROR, 1) == failure[-1] and b.m.read(COMPLETE, 1) == 1)
		require(b.m.read(HANDLE+6, 1) == (0x83 if write else 0x81))
		require(b.m.read(HANDLE+8) == b.m.read(DONE) == position and b.m.read(HANDLE+12) == LENGTH)
		require(b.u.mem_read(PAYLOAD, LENGTH+4) == visible+b"\xcd"*4)
	latched(boards, operation, position)
	# The model accepted the data before CMD12. The cursor excludes the failed transfer.
	expected = incoming[:changed]+data[changed:] if write else data
	read_back(boards, expected)
	return expected


def verify(sections, entries, raw=None, offsets=None):
	rng = Random(0x3a684)
	data = rng.randbytes(LENGTH)
	systems = list(models(sections, entries, raw, offsets))
	volume = Volume(5000, 4, 2048)
	boards = mount(systems, volume, 2, False, cls=StopBoard)
	exchange(boards, data, True)
	sector = boards[0].stops[0][1]
	with scratch(boards):
		hardware(boards, sector, data[:2048])
		for write, number, failure in product((False, True), (0, 1), FAILURES):
			for b in boards:
				b.dma_first = bool(number)
			data = faulty_file(boards, sector, data, write, number, failure, rng)
	send(boards, b"M114\n")
	for b in boards:
		require(sum(bool(s[3]) for s in b.stops) == 40)
		require(sum(command == 12 for command, _ in b.card.commands) == len(b.stops))
		require(not b.m.read(LOCKS))
		b.check()
	board = boards[0]
	return dict(resets=1, commands=2, probes=board.probes, sdio=len(board.served),
		stops=len(board.stops), stop_errors=40, reopens=20)
