"""Replay a recovery record with SDIO, SPI flash, display and pin-level EEPROM."""
from collections import Counter
from contextlib import ExitStack

from board_devices import Devices, check_start
from display_leveling import PAGE
from display_prompts import DIALOG
from display_resources_linked import PanelResources
from machine import FLASH, Machine, require
from sd_blocks import LOCKS, VOLUME
from sd_board_irq import END, InterruptBoard
from sd_board_mount import COMMANDS, NAMES, Volume, compare, models, save, send
from sd_files import FILE
from sd_position import CURRENT, MOUNTED, RECORD, floating
from sd_resume_file import HANDLE

MIRROR_READ = Counter(("read", i) for i in range(2048))
READBACK = (*range(0x461, 0x465), *range(0x470, 0x474))
CHANGES = (*range(0x470, 0x474), 0x46c, 0x46d, 0x46b, 0x494, 0x496, 0x497, 0x49a,
	*range(0x461, 0x465), 0x469, 0x46a, 0x44c)
EMPTY = {FLASH+0x26114: b"\0"}


class CardDevices(InterruptBoard, Devices):
	"""Use the four board boundary responses and no display or memory service hooks."""
	devices = ()
	limits = Devices.limits


def check_dialog(board, old, fault, sector):
	m = board.m
	require(not board.calls and m.read(PAGE, 1) == 21 and m.read(DIALOG, 1) == 2)
	require([m.read(DIALOG+i, 2) for i in (4, 6, 12, 14)] == [2, 3, 5, 6])
	require(not m.read(FILE+MOUNTED, 1) and not m.read(HANDLE) and not m.read(LOCKS))
	require(board.disk.blocks == old.disk.blocks)
	require(board.disk.transfers[-1] == (False, sector, 1, fault))
	require(board.served[-1] == (2 if fault else END))
	require(m.read(RECORD, 1) == 0xa8 and board.eeprom[0x44c] == 0xa8)
	require(m.read(CURRENT+8) == floating(0 if fault else 1))
	require(board.eeprom[0x494] == (0 if fault else 84))
	require(m.read(RECORD+29, 2) == (0 if fault else 25))
	expected = MIRROR_READ.copy()
	expected.update(("write", i) for i in ([0x44c] if fault else CHANGES))
	if not fault:
		expected.update(("read", i) for i in READBACK)
	require(board.chip.access == expected)
	if fault:
		require(board.eeprom[:0x44c] == old.eeprom[:0x44c] and board.eeprom[0x44d:] == old.eeprom[0x44d:])


def verify(sections, entries, raw=None, offsets=None):
	systems = list(models(sections, entries, raw, offsets))
	resources = PanelResources(Machine(sections, {}), entries)
	volume = Volume(90000, 2, 2048)
	previous = []
	events, interrupts, accesses = [], 0, 0
	sector = None
	for stage, fill in enumerate((0x5b, 0xc3, 0x9a)):
		fresh, fault = stage == 0, stage == 1
		boards = []
		with ExitStack() as devices:
			for i, (code, functions, stock) in enumerate(systems):
				image = bytes(2048) if fresh else previous[i].eeprom
				blocks = volume.blocks if fresh else previous[i].disk.blocks
				board = CardDevices(code, functions, image, True, stock)
				reads = volume.mount_reads()
				board.attach_irq(volume, 2, blocks, len(reads) if fault else None, 2)
				devices.enter_context(board.attach(resources, 0xee if fresh else 0, labels=EMPTY))
				board.start(fill)
				board.check()
				require(board.m.read(VOLUME, 1) == 3 and board.starts == [0, 0])
				require(board.opens == [(p, 1) for p in NAMES])
				require(board.disk.transfers[:len(reads)] == [(False, n, 1, False) for n in reads])
				if fresh:
					require(len(board.disk.transfers) == len(reads))
					check_start(board, 0xee, True)
				else:
					require(len(board.disk.transfers) == len(reads)+1)
					check_dialog(board, previous[i], fault, sector)
				boards.append(board)
			compare(boards, ("devices", stage))
			events.append(len(boards[0].m.events))
			if fresh:
				sector = save(boards)
			else:
				send(boards, b"M114\n")
				height = 0 if fault else 1
				require(b"X:0.00 Y:0.00 Z:%d.000" % height in boards[0].uart[-1])
				require(boards[0].m.read(PAGE, 1) == 21)
				require(boards[-1].visits["q5_dialog_screen"] == 1)
			for board in boards:
				board.check()
				require(not board.calls and board.chip.access == boards[0].chip.access)
			interrupts += len(boards[0].served)
			accesses += boards[0].chip.access.total()
			previous = boards
	return dict(resets=len(events), commands=len(COMMANDS)+2, interrupts=interrupts,
		eeprom=accesses, startup_events=events)
