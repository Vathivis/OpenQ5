"""Run a C test provider through the real file reader on a generated card."""
from collections import Counter
from io import BytesIO
from pathlib import Path
from struct import pack

from elftools.elf.elffile import ELFFile
import unicorn as uc
from unicorn import arm_const as arm

import build
from board_link import CONFIG_FILE
from machine import REGS, require
from provider_test import LinkedResponses
from sd_board_mount import MountedBoard, NAMES, Volume
from sd_blocks import LOCKS, VOLUMES, VOLUME
from sd_config_tail import CHANGED, CONFIG, FILE, LINE, MIRROR, UI, fragments
from sd_independent import Files, Independent, opened
from sd_profile import PATH, read_config
from sd_startup_link import memory_bus


class Profile(Independent):
	def mock(self, name, handler):
		key = "q5_"+name
		m = self.rewrite
		m.handlers[key] = handler
		pc = self.entries[key]
		m.cpu.hook_add(uc.UC_HOOK_CODE, m.service, key, pc, pc)


def store(m, src, dest, length, _=None):
	require(dest in (0x111a, 0x11e6, 0x12b2, 0x137e, 0x144a))
	require(0 < length <= 201 and m.read(src+length-1, 1) == 0)
	m.events.append(("spi", dest, bytes(m.cpu.mem_read(src, length))))


def attach(pair):
	pair.write(MIRROR, bytes(2048))
	pair.write(UI, bytes(0x400))
	pair.write(CHANGED, 0)
	chips = memory_bus(pair, bytes(2048))

	pair.mock("spi_write", store)
	return chips


def snapshot(m, chip, events):
	mirror = bytes(m.cpu.mem_read(MIRROR, 2048))
	require(mirror == chip)
	return bytes(m.cpu.mem_read(UI, 0x400)), mirror, m.read(CHANGED), events


def stock_lines(pair, data):
	pair.reset()
	events = []
	with fragments(pair) as view, pair.intercept("nv_write", "nv_read", "spi_write"):
		chips = attach(pair)
		for line in data.splitlines(keepends=True):
			if not line.endswith(b"\n"):
				line += b"\n"
			require(len(line) <= 740)
			view.write(LINE, line.ljust(1024, b"\0"))
			view.call("config_line_tail", FILE, LINE, 0, results=1, limit=500000)
			events.extend(pair.original.events)
		return snapshot(pair.original, chips[pair.original], events)


def card(pair, clusters, kind, data):
	fs = Files(pair, clusters, kind, 1, 0)
	fs.start(0x5a)
	cluster = None
	if data is not None:
		require(fs.call(opened, PATH, 7) == 0)
		for i in range(0, len(data), 1024):
			fs.write(data[i:i+1024])
		cluster = pair.rewrite.read(FILE+16)
		fs.close()
	return fs, cluster


def test_card(sections, entries, provider, data, clusters=1024, kind=1, *, ok=True, failed=False):
	pair = Profile(sections, entries)
	fs, cluster = card(pair, clusters, kind, data)
	m = pair.rewrite
	before = fs.disks[0].blocks.copy()
	chip = attach(pair)[m]
	m.cpu.ctl_flush_tb()

	def read(p):
		return m.run(provider, (CONFIG_FILE, FILE), list(range(13)), 1, 50000000, 0)[0]

	error = (False, fs.data+cluster-2) if failed else None
	status = fs.call(read, fail=error)
	require(status == ok, "Configuration reply", status, ok)
	require(not m.read(LOCKS) and not m.read(LOCKS+12))
	require(m.read(VOLUMES+4) == VOLUME and before == fs.disks[0].blocks)
	events = [event for event in m.events if event[0] in ("store", "load", "spi")]
	return snapshot(m, chip, events)


def synthetic():
	# One key begins four bytes before a 128-byte read boundary, another
	# crosses a sector transition. The final record has no line ending.
	prefix = b"#"+b" "*122+b"\n>cfg_G33_delta_radius 88\r\n"
	return (prefix+b"#"+b" "*(506-len(prefix))+b"\n>cfg_Standby_gap_time 93\n"
		b">cfg_endstop_high_diff1:-21,32\r\n>message_type:unit\n"
		b">EXT1_Z_OFFSET 1.25\n>cfg_insert_det_module 1\n"
		b">cfg_set_pla_bed_temp 65\n>cfg_screen_overturn_180:0xee\n"
		b">cfg_G33_delta_radius 92")


def checks(sections, entries, provider, pair=None, directory=None):
	sample = synthetic()
	cards = ((1024, 1), (7000, 2), (70000, 2))
	empty = bytes(0x400), bytes(2048), 0, []
	for data, valid, fail in ((None, True, False), (b"", True, False),
			(b"#"*739+b"\n", True, False), (b"#"*740+b"\n", False, False),
			(b">cfg_G33_delta_radius 72\0", False, False), (sample, False, True)):
		require(test_card(sections, entries, provider, data, ok=valid, failed=fail) == empty)
	count = 6
	for data in ([sample, read_config(directory)] if pair is not None else [sample]):
		expected = stock_lines(pair, data) if pair is not None else None
		for clusters, kind in cards:
			actual = test_card(sections, entries, provider, data, clusters, kind)
			if expected is not None:
				require(actual == expected, "File effects differ", len(data), clusters,
					[i for i, (a, b) in enumerate(zip(actual, expected)) if a != b])
			else:
				expected = actual
			ui, mirror, changed, events = actual
			if data == sample:
				require(ui[0x1f4:0x1fc] == pack("<ii", -21, 32))
				require(ui[0x64:0x68] == pack("<f", 65) and ui[0x1e1] == 1)
				require(ui[0x374:0x378] == mirror[0x7e1:0x7e5] == pack("<I", 92))
				require(mirror[0x5bd:0x5c1] == pack("<I", 93))
				require(mirror[0x7c0:0x7c4] == pack("<f", 1.25))
				require(("spi", 0x12b2, b"unit\0") in events)
			else:
				require(Counter(row[0] for row in events) == {"store": 20, "load": 12, "spi": 5})
			count += 1
	return count


class ProfileBoard(LinkedResponses, MountedBoard):
	executable = "profile_provider.elf"
	devices = (*MountedBoard.devices, "spi_write")
	limits = dict(count=50000000)

	def configuration(self):
		# None of the 31 recovered keys changes the geometry selection.
		require(not self.delta and self.m.read(CONFIG+4, 1) == 0)

	def device(self, u, pc, size, name):
		if name != "spi_write":
			return super().device(u, pc, size, name)
		store(self.m, *(u.reg_read(reg) for reg in REGS[:3]))
		self.calls[name] += 1
		u.reg_write(arm.UC_ARM_REG_PC, u.reg_read(arm.UC_ARM_REG_LR))


def run_boot(sections, entries, data, radius, writes):
	fs, _ = card(Independent(sections, entries), 7000, 2, data)
	board = ProfileBoard(sections, entries, bytes(2048), False)
	# The C provider registers drive 1. No test-side registration call.
	board.attach_card(Volume(7000, 1, 0), 2, fs.disks[0].blocks, False)
	board.start(0x5a)
	require(board.opens == [(name, 1) for name in (PATH, *NAMES)])
	require(board.m.read(VOLUMES+4) == VOLUME and not board.m.read(LOCKS))
	require(board.calls["spi_write"] == writes and board.disk.blocks == fs.disks[0].blocks)
	require(board.m.read(CONFIG+0x158) == board.m.read(MIRROR+0x7e1) == radius)
	require(board.eeprom[0x7e1:0x7e5] == pack("<I", radius))
	board.send(b"M114\n")
	require(board.uart[-1] == b"M114\nok 0\r\nX:0.00 Y:0.00 Z:0.000 E:0.0000\r\n")


def verify(archive, owners, pair=None, directory=None):
	source = Path(__file__).with_name("profile_provider.c")
	sections, entries, imports = build.link_test(archive, owners, application=True, provider=source)
	require(not imports and entries.keys() == owners.keys())
	elf = ELFFile(BytesIO((build.OUT/ProfileBoard.executable).read_bytes()))
	provider = build.symbols(elf)["openq5_resume"] & ~1
	count = checks(sections, entries, provider, pair, directory)
	run_boot(sections, entries, None, 80, 0)
	run_boot(sections, entries, synthetic(), 92, 1)
	if directory is not None:
		run_boot(sections, entries, read_config(directory), 86, 5)
	return dict(cards=count, boots=2+int(directory is not None))
