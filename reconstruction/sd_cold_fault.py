"""Fail each read through the cold resume scan, then restart on the same media."""
from collections import deque
from itertools import product
from struct import pack

from machine import require
from sd_blocks import LOCKS, VOLUME
from sd_card import ARG, RESP, STATUS as SD_STATUS, reg
from sd_cold_resume import boot, reset
from sd_config_defaults import MIRROR
from sd_files import FILE, POSITION
from sd_init import command_list
from sd_main_loop import section
from sd_media import PATH as JOB
from sd_open import close
from sd_position import (ACTIVE, AXES, BED, CONFIG, CURRENT, FIRST, HEATERS, MOUNTED,
	OFFSET, RECORD, SECOND, floating)
from sd_power import OK
from sd_print_link import LINKED
from sd_receiver_retry import Media
from sd_reopen import SELECTED
from sd_restart_fault import STEP, begin, save
from sd_resume_file import HANDLE, SCALE, TOOL
from sd_resume_link import CONSOLE, RX, mapped_input
from sd_scan import PENDING, output, text
from sd_startup_link import SIZE
from sd_startup_resume import display, main_section, run


class ReadFault(Media):
	def __init__(self, medium, fail):
		super().__init__(medium, "byte", None)
		self.fail = fail
		self.reads = []

	def begin(self, cpu, pc, size, data):
		# A retry in the scanner initializes once before registration and
		# once more during the new mount, after the loader's first mount.
		require(not any(self.replies.values()) and self.starts < 3)
		self.starts += 1
		self.replies = {a: deque(values) for a, values in self.card.ports.items()}

	def transfer(self):
		disk = self.disk
		sector = disk.reg(ARG) // (1 if disk.kind == 2 else 512)
		# The language call separates the loader from the job reopen.
		loading = not any(e[0] == "display" for e in disk.m.events)
		error = len(self.reads) == self.fail
		disk.fail = (False, sector) if error else None
		result = disk.transfer()
		require(disk.transfers[-1] == (False, sector, 1, bool(error)))
		self.reads.append((sector, loading))
		if error:
			self.hits += 1
		return result


def mount(pair, disk, fail, prefix, starts):
	cards = [ReadFault(medium, fail) for medium in disk.media]
	view, end = main_section(pair)
	hooks = []
	try:
		for card in cards:
			hooks.append((card.disk.m.cpu, card.attach(pair)))
		run(view, end)
	finally:
		for cpu, hook in hooks:
			cpu.hook_del(hook)
			cpu.ctl_flush_tb()
	for card in cards:
		require(card.reads[:fail+1] == prefix and card.hits == 1, card.reads, prefix, card.hits)
		require(card.starts == starts and not any(card.replies.values()), card.starts, starts)
		cmds = command_list(e for e in card.disk.m.events if len(e) == 4)
		sequence = card.card.commands
		require(sum(cmds[i:i+len(sequence)] == sequence for i in range(len(cmds))) == starts)


def check(disk, memory, blocks, marker, start, plan, index):
	pair = disk.pair
	m = pair.original
	chips = {device: bytearray(data) for device, data in memory.items()}
	for chip in chips.values():
		chip[0x44c] = marker
	reset(pair, chips, disk.media[0].kind, 0x7d)
	require(pair.call("volume_register", 1, VOLUME, results=1) == 0)
	pair.write(FILE+MOUNTED, 1, 1)
	pair.write(HEATERS, pack("<II", FIRST, SECOND))
	pair.write(CONFIG+0x74, bytes((1, 1)))
	pair.write(TOOL, FIRST)
	pair.write(SCALE, floating(80))
	pair.write(CONSOLE+16, RX)
	reg(pair, SD_STATUS, OK)
	reg(pair, RESP, 0x900)
	display(pair)
	output(pair)
	# A missing FAT32 information sector is tolerated. An unreadable
	# payload still sets the scan marker. Other failures prevent opening.
	fault = plan[index][0]
	loaded = fault in ("info", "folder", "fat", "command")
	expected = 0xa8 if loaded or fault == "payload" else marker
	screen = "dialog_screen" if fault == "folder" else "menu_01" if expected == 0xa9 else "menu_06"
	starts = 1+int(index < 2 and expected != 0xa9)+2*int(fault in ("fat", "command"))
	prefix = [(sector, name not in ("folder", "fat", "command")) for name, sector in plan[:index+1]]
	disk.call(mount, disk, index, prefix, starts)
	require(m.cpu.mem_read(MIRROR, SIZE) == chips[m] == chips[pair.rewrite])
	require(chips[m][0x44c] == m.read(RECORD, 1) == expected)
	stores = [e[1] for e in m.events if e[0] == "store"]
	require(stores == ([0x470, 0x46c, 0x46b, 0x494, 0x496, 0x49a, 0x461, 0x469, 0x44c]
		if loaded else [0x44c] if fault == "payload" else []), stores)
	require([e[1] for e in m.events if e[0] == "display"] == ["language_labels", screen])
	require(not m.read(HANDLE) and not m.read(FILE+ACTIVE, 1) and not m.read(PENDING, 1))
	position = start+STEP[1] if loaded else start
	require(m.read(RECORD+36) == position)
	if screen == "menu_06":
		require(m.read(FILE) == VOLUME and m.read(LOCKS) == VOLUME and m.string(SELECTED) == JOB)
		require(b"File selected" in text(m) and m.read(POSITION) == m.read(FILE+OFFSET) == position)
		require(m.read(AXES) == (4 if expected == 0xa7 else floating(21 if loaded else 11)))
		require(m.read(FIRST+12) == floating(211 if loaded else 202))
		require(m.read(BED+12) == floating(56 if loaded else 61))
	else:
		require(not m.read(FILE) and not m.read(LOCKS) and b"File selected" not in text(m))
		require((b"file.open failed" in text(m)) == (screen == "dialog_screen"))
	# Keep the entire EEPROM from the failed run and lose volatile state.
	boot(pair, disk, chips, 1, 0x9a, "menu_06")
	require(chips[m][0x44c] == 0xa8 and m.read(RECORD+36) == m.read(POSITION) == start+STEP[1])
	require(m.read(AXES) == floating(21) and m.read(CURRENT+8) == floating(1.25))
	disk.call(close)
	require(not m.read(LOCKS) and all(medium.blocks == blocks for medium in disk.media))


def verify(pair):
	with mapped_input(pair), pair.intercept(*LINKED, "language_labels", "menu_30"):
		with section(pair, 0x1047c, "loop_after_scan") as view:
			for clusters, kind in product((1000, 5000, 90000), (0, 2)):
				start = 497 if kind == 0 else 1022
				disk, chips, root = begin(pair, view, clusters, kind, start, 1)
				calls, images = save(disk, view, 1)
				# Use a clean restart to collect the subdirectory, FAT and data LBAs.
				cursor = len(disk.media[0].transfers)
				copy = {device: bytearray(data) for device, data in chips.items()}
				boot(pair, disk, copy, 1, 0x4b, "menu_06")
				normal = [t[1] for t in disk.media[0].transfers[cursor:]]
				plan = [("card", 0), ("partition", 2048)]
				if clusters == 90000:
					plan.append(("info", 2049))
				plan += [("root", root), ("payload", calls[3][1])]
				plan.append(("folder", normal[len(plan)]))
				if start+STEP[1] > 1024:
					plan.append(("fat", disk.first))
				plan.append(("command", normal[-1]))
				require(normal == [sector for _, sector in plan])
				require(normal[-1] > disk.data and normal[-1] != calls[3][1])
				for marker, index in product((0xa7, 0xa8, 0xa9), range(len(plan))):
					check(disk, chips, images[-1][0], marker, start, plan, index)
