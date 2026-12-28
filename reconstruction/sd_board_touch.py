"""Restore a fragmented job onto the real pause page and submit a touch request."""
from contextlib import ExitStack
from struct import pack

from unicorn import arm_const as arm

from display_confirm import ACTIONS
from display_dispatch_test import FLAGS
from display_job_test import FIRST, FORMATS
from display_leveling import PAGE
from display_panel_linked import HOME_KEYS, HOME_SMALL, image_counts, test_flash
from display_print_test import PRINT
from display_reset_board import PanelDevice, touch
from display_resources_linked import PanelResources
from eeprom_device import EEPROM
from machine import FLASH, Machine, require
from sd_blocks import LOCKS, VOLUME
from sd_board_devices import CardDevices
from sd_board_irq import END
from sd_board_mount import COMMANDS, NAMES, MountedBoard, compare, models, save, send
from sd_board_resume import CHAIN, JOB, prepare
from sd_card import ERROR
from sd_files import FILE, POSITION
from sd_position import ACTIVE, MOUNTED, OFFSET, RECORD
from sd_reopen import STATUS
from sd_scan import PENDING

PAUSED = (0x26e3c, 0x26e4c, 0x26e5c, 0x26e6c, 0x26e78, 0x26e88)
RUNNING = (0x4b8f0, 0x4b900, 0x4b910, 0x4b920, 0x4b930, 0x4b948)


class JobPanel(PanelDevice):
	def __init__(self, sections, entries):
		self.resources = PanelResources(Machine(sections, {}), entries)
		self.extra = {FLASH+0x25884: b"%d/%d\0", FLASH+0x2582c: b"%u\0", FLASH+0x254c8: b"%u\0",
			FLASH+0x26df4: b"\0", FLASH+0x4b8a0: b"\0"}
		for offset, count in FORMATS.items():
			self.extra[FLASH+offset] = b"%d/%d\0" if count == 2 else b"%d\0"
		icons = [(name, 32, 35) for name in HOME_SMALL]
		icons.extend((name, 78, 104) for name in HOME_KEYS+PAUSED+RUNNING)
		self.files = test_flash(self.extra, icons, 0)
		self.files.update({0: pack("<I", 0xaa558761), 0x600000: bytes(4)})


class JobBoard(CardDevices):
	def connect(self, stack, panel, volume, blocks, resume):
		self.attach_irq(volume, 2, blocks)
		self.masked = []
		self.bus = stack.enter_context(panel.attach(self.m, original=self.original))
		self.chip = EEPROM(self.m, self.eeprom)
		stack.enter_context(self.chip.attach())
		if resume:
			self.at(self.entries["q5_load_resume_file"], self.mount_input)

	def mount_input(self, u, pc, width, data):
		require(self.m.read(VOLUME, 1) == self.volume.fat and not self.m.read(FILE+MOUNTED, 1))
		self.m.write(FILE+MOUNTED, 1, 1)
		self.m.events.append(("mounted",))

	def transfer(self):
		if not self.u.reg_read(arm.UC_ARM_REG_PRIMASK):
			return super().transfer()
		# The scanner disables interrupts. Deliver DMA TC to the polling loop
		# without entering any ISR or setting the driver's completion byte.
		require(not self.pending and not self.suspended and not self.m.read(ERROR, 2))
		self.disk.fail = False
		value = MountedBoard.transfer(self)
		write, sector, count, failed = self.disk.transfers[-1]
		require(not write and count == 1 and not failed and not self.m.read(ERROR, 2))
		self.masked.append(sector)
		return value


def boot(stack, systems, panel, volume, old=None):
	boards = []
	for i, (code, entries, raw) in enumerate(systems):
		image = bytearray(old[i].eeprom) if old else bytearray(2048)
		if old:
			image[0x474:0x494] = JOB.ljust(32, b"\0")
		board = JobBoard(code, entries, image, True, raw)
		board.connect(stack, panel, volume, old[i].disk.blocks if old else volume.blocks, bool(old))
		board.start(0x9d if old else 0xc3)
		boards.append(board)
	compare(boards, "pause" if old else "fresh")
	return boards


def waiting(board, page, offset):
	m = board.m
	require(m.read(PAGE, 1) == page and not board.calls)
	require(all(m.read(FIRST[page]+24*i, 2) for i in range(6)))
	require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.read(RECORD, 1) == 0xa8)
	require(m.read(POSITION) == m.read(FILE+OFFSET) == offset and m.read(STATUS, 1) == 4)
	require(not m.read(FILE+ACTIVE, 1) and not m.read(PENDING, 1))
	require(m.read(PRINT+5, 1) == (page == 5) and m.read(FLAGS, 1) == (2 if page == 5 else 0))


def paused(boards, before, sector, data, offset):
	for board, old in zip(boards, before, strict=True):
		m, vol = board.m, board.volume
		waiting(board, 6, offset)
		first, second = [vol.data+(c-2)*vol.size for c in CHAIN]
		reads = vol.mount_reads()+[sector]
		masked = [*range(first, first+vol.size), vol.first, second, first+vol.size-1]
		require(board.masked == masked and board.served == [END]*len(reads))
		require(board.disk.transfers == [(False, n, 1, False) for n in reads+masked])
		require(board.disk.blocks == old.disk.blocks and board.opens == [(p, 1) for p in (*NAMES, JOB)])
		require(not board.u.reg_read(arm.UC_ARM_REG_PRIMASK))
		require(board.uart[-1].endswith(b" Size:%d\r\nFile selected\r\n" % len(data)))
		require(m.read(ACTIONS+40, 2) == 0 and board.chip.access == boards[0].chip.access)
	require(boards[-1].visits["q5_sdio_irq"] == len(boards[-1].served))
	send(boards, b"M114\n")
	image_counts(boards[0].m, len(HOME_SMALL+HOME_KEYS), 6, 78*104)
	require(b"Z:1.000" in boards[0].uart[-1])


def request(boards, offset):
	reads = list(boards[0].disk.transfers)
	touch(boards, 22, 75, 5)
	compare(boards, "resume request")
	image_counts(boards[0].m, len(HOME_SMALL+HOME_KEYS+PAUSED), 6, 78*104)
	for board in boards:
		waiting(board, 5, offset)
		require(board.m.read(ACTIONS, 2) == 1015 and board.m.read(ACTIONS+40, 2) == 0x0101)
	require(boards[-1].visits["q5_ui_action"] == boards[-1].visits["q5_print_time_start"] == 1)
	# The queued UI request sets bit 1. No input from a missing service is
	# supplied here. One further serial command must leave the job in place.
	send(boards, b"M114\n")
	for board in boards:
		waiting(board, 5, offset)
		require(board.disk.transfers == reads and b"Z:1.000" in board.uart[-1])


def verify(sections, entries, raw=None, offsets=None):
	systems = list(models(sections, entries, raw, offsets))
	panel = JobPanel(sections, entries)
	volume, data, offset = prepare(1000, 1, 2048)
	with ExitStack() as stack:
		before = boot(stack, systems, panel, volume)
		sector = save(before)
		for board in before:
			require(not board.masked and not board.calls)
			board.check()
	with ExitStack() as stack:
		boards = boot(stack, systems, panel, volume, before)
		paused(boards, before, sector, data, offset)
		request(boards, offset)
	return dict(resets=2, commands=len(COMMANDS)+2, touches=1, masked_reads=len(boards[0].masked),
		sdio=len(boards[0].served)+len(before[0].served))
