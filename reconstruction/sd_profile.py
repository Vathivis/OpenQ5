"""Drive the mapped settings blocks from a file on simulated SD media."""
from collections import Counter
from copy import copy
from hashlib import sha256
from struct import pack
from zipfile import ZipFile

from leveling import CONFIG_SHA
from machine import SRAM, require
from mesh_build import source
from sd_config_tail import CONFIG, CONFIG_VOLUME, LINE, MISSING, UI, fragments
from sd_files import DONE, FILE
from sd_media import Session, direct
from sd_open import opened, close
from sd_startup_link import memory_bus
from settings import MIRROR

NAME = b"robin_nano_config.txt"
PATH = b"1:/" + NAME
SAVED = b"TEST.OLD"
BUFFER = SRAM + 0x5000
OLD, NEW = SRAM+0x8000, SRAM+0x8080


def read_config(directory):
	with ZipFile(directory/source[0][0]) as z:
		member, = [name for name in z.namelist() if name.endswith("/"+NAME.decode())]
		data = z.read(member)
	require(sha256(data).hexdigest() == CONFIG_SHA, "Unexpected stock configuration")
	return data


def write_file(disk, data):
	pair = disk.pair
	require(disk.call(opened, PATH, mode=7) == 0)
	for start in range(0, len(data), 1024):
		block = data[start:start+1024]
		pair.write(BUFFER, block)
		require(disk.call(direct, "file_write", len(block), BUFFER) == 0)
		require(pair.original.read(DONE) == len(block))
	disk.call(close)


def read_file(disk, count, size):
	# Framing is an explicit input. No invisible line reader is assumed.
	data = bytearray()
	pair = disk.pair
	while True:
		require(disk.call(direct, "file_read", count, BUFFER) == 0)
		got = pair.original.read(DONE)
		if got == 0:
			break
		data.extend(pair.original.cpu.mem_read(BUFFER, got))
		require(len(data) <= size)
	require(len(data) == size)
	return bytes(data)


def feed_lines(view, data):
	screen, calls = [], Counter()
	for line in data.splitlines(keepends=True):
		require(len(line) <= 740)
		view.write(LINE, line.ljust(1024, b"\0"))
		status = view.call("config_line_tail", FILE, LINE, 0, results=1, limit=500000)
		if b">cfg_screen_overturn_180" in line:
			screen.append(status)
		else:
			require(status == MISSING)
		calls.update(e[0] for e in view.original.events)
	require(screen == [0xee, MISSING])
	require(calls == {"store": 20, "load": 12, "spi": 5}, calls)


def profile(pair, data, clusters, kind, chunk):
	disk = Session(pair, kind, clusters, 1, 0, volume=CONFIG_VOLUME)
	write_file(disk, data)
	require(disk.call(opened, PATH) == 0)
	replay = read_file(disk, chunk, len(data))
	require(replay == data)
	with fragments(pair) as view:
		with pair.intercept("nv_write", "nv_read", "spi_write"):
			chips = memory_bus(pair, bytes(2048))

			def store(m, src, dest, length, _):
				require(dest in (0x111a, 0x11e6, 0x12b2, 0x137e, 0x144a))
				require(0 < length <= 201 and m.read(src+length-1, 1) == 0)
				m.events.append(("spi", dest, bytes(m.cpu.mem_read(src, length))))

			pair.mock("spi_write", store)
			feed_lines(view, replay)
			m = pair.original
			require(chips[m] == chips[pair.rewrite] == m.cpu.mem_read(MIRROR, 2048))
			require(m.cpu.mem_read(UI+0x1f4, 24) == pack("<6i", -80, -48, 80, -48, 0, 90))
			require(m.read(CONFIG+0x158) == 86 and m.read(MIRROR+0x7e1) == 86)
			require(m.cpu.mem_read(UI+0x60, 8) == pack("<ff", 210, 50))
			require(m.read(MIRROR+0x5bd) == 600)
		# The original path pointers are inherited. Use explicit test names.
		pair.write(OLD, PATH+b"\0")
		pair.write(NEW, SAVED+b"\0")
		pair.write(FILE+0x2f4, pack("<II", OLD, NEW))
		require(disk.call(lambda p: view.call("config_finish_file", FILE, results=1, limit=2000000)) == 0)
		require(disk.call(opened, PATH) == 4)
		require(disk.call(opened, b"1:/"+SAVED) == 0)
		require(read_file(disk, 512, len(data)) == data)
		disk.call(close)
		return view.counts.total()


def verify(pair, directory):
	data = read_config(directory)
	# Count the parser blocks separately from file setup and card commands.
	card = copy(pair)
	card.counts = Counter()
	total = 0
	for clusters, kind, chunk in ((1024, 1, 127), (7000, 2, 512), (70000, 2, 1024)):
		total += profile(card, data, clusters, kind, chunk)
	return total
