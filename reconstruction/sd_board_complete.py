"""Continue from a verified request using an explicit active-file input, then restart."""
from contextlib import ExitStack

from board_link import TIM2, TIM4
from display_dispatch_test import FLAGS
from display_leveling import PAGE
from display_panel_linked import HOME_KEYS, HOME_SMALL, image_counts
from display_print_test import PRINT
from machine import require
from sd_blocks import LOCKS, VOLUME
from sd_board_devices import MIRROR_READ
from sd_board_irq import END
from sd_board_mount import COMMANDS, NAMES, compare, models, save, send
from sd_board_resume import CHAIN, DONE, FAN, OUTPUTS, TAIL, prepare
from sd_board_touch import JobBoard, JobPanel, boot, paused, request
from sd_files import FILE, POSITION
from sd_init import command_list
from sd_position import ACTIVE, CURRENT, OFFSET, RECORD, floating
from sd_reopen import STATUS
from sd_scan import PENDING


def foreground(boards, label):
	for board in boards:
		first = len(board.card.commands)
		board.m.events.clear()
		board.respond()
		board.run_to_poll(board.resume)
		board.advance()
		require(command_list(e for e in board.m.events if e[0] == "write") == board.card.commands[first:])
	compare(boards, label)


def dispatch(boards, offset, data):
	# A separate input starts file consumption. Do not clear the request
	# bit or change the service responses to infer a missing transition.
	start = len(boards[0].disk.transfers)
	before = boards[-1].visits["q5_dispatch_command"]
	for board in boards:
		require(board.m.read(FLAGS, 1) == 2 and not board.m.read(FILE+ACTIVE, 1))
		board.m.write(FILE+ACTIVE, 1, 1)
	for index, (line, reply) in enumerate(zip(TAIL, OUTPUTS, strict=True)):
		foreground(boards, line)
		offset += len(line)
		require(boards[-1].visits["q5_dispatch_command"] == before+index+1)
		for board in boards:
			m = board.m
			require(m.read(POSITION) == m.read(FILE+OFFSET) == offset)
			require(not m.read(PENDING, 1) and m.read(FILE+ACTIVE, 1) == 1)
			require(m.read(PAGE, 1) == 5 and m.read(STATUS, 1) == 4 and m.read(RECORD, 1) == 0xa8)
			require(m.read(CURRENT+8) == floating(2) and m.read(FAN, 1) == (73 if index >= 2 else 84))
			require(board.uart[-1] == reply)
			require(board.chip.access == boards[0].chip.access)
	require(offset == len(data))
	for board in boards:
		vol = board.volume
		second = vol.data+(CHAIN[1]-2)*vol.size
		require(board.disk.transfers[start:] == [(False, second, 1, False)])
		require(board.clock.count[TIM2] and board.clock.count[TIM4])
	return start+1


def finish(boards, first, length):
	access = boards[0].chip.access.copy()
	access["write", 0x44c] += 1
	foreground(boards, b"EOF")
	for board in boards:
		m, vol = board.m, board.volume
		require(m.read(RECORD, 1) == board.eeprom[0x44c] == 0xa9 and board.chip.access == access)
		require(board.uart[-1] == DONE and not m.read(FILE+ACTIVE, 1) and not m.read(STATUS, 1))
		require(m.read(PAGE, 1) == 5 and m.read(FLAGS, 1) == 2 and m.read(PRINT+5, 1) == 1)
		require(m.read(POSITION) == m.read(FILE+OFFSET) == length)
		require(m.read(FILE) == m.read(LOCKS) == VOLUME and not m.read(LOCKS+12))
		expected = [(False, vol.root), (True, vol.root), (False, vol.first), (True, vol.first),
			(True, vol.first+vol.width), (True, vol.base+1)]
		require(board.disk.transfers[first:] == [(w, s, 1, False) for w, s in expected])
		require(board.served == [END]*(len(board.disk.transfers)-len(board.masked)))
		blocks = board.disk.blocks
		require(blocks[vol.root][32] == 0xe5 and blocks[vol.root][64:] == vol.blocks[vol.root][64:])
		require(blocks[vol.first] == blocks[vol.first+vol.width] == vol.blocks[vol.first])
		for cluster in CHAIN:
			for i in range(vol.size):
				sector = vol.data+(cluster-2)*vol.size+i
				require(blocks[sector] == vol.blocks[sector])
	require(boards[-1].visits["q5_sdio_irq"] == len(boards[-1].served))
	require(boards[-1].visits["q5_fat_unlink"] == 1)


def completed(stack, systems, panel, boards):
	after = []
	for (code, entries, raw), old in zip(systems, boards, strict=True):
		board = JobBoard(code, entries, old.eeprom, True, raw)
		board.connect(stack, panel, old.volume, old.disk.blocks, False)
		board.start(0xe7)
		board.check()
		m = board.m
		require(not board.calls and m.read(PAGE, 1) == 1 and not board.masked)
		require(board.chip.access == MIRROR_READ and board.eeprom == old.eeprom)
		require(m.read(RECORD, 1) == 0xa9 and not m.read(FLAGS, 1) and not m.read(PRINT+5, 1))
		require(not m.read(FILE) and not m.read(LOCKS))
		require(board.disk.blocks == old.disk.blocks and board.opens == [(p, 1) for p in NAMES])
		require(board.disk.transfers == [(False, n, 1, False) for n in old.volume.mount_reads()])
		after.append(board)
	compare(after, "home after EOF")
	send(after, b"M114\n")
	require(b"X:0.00 Y:0.00 Z:0.000 E:0.0000" in after[0].uart[-1])
	image_counts(after[0].m, len(HOME_SMALL), len(HOME_KEYS), 78*104)
	return after


def verify(sections, entries, raw=None, offsets=None):
	systems = list(models(sections, entries, raw, offsets))
	panel = JobPanel(sections, entries)
	volume, data, offset = prepare(90000, 2, 2048)
	with ExitStack() as stack:
		before = boot(stack, systems, panel, volume)
		sector = save(before)
		for board in before:
			board.check()
	with ExitStack() as stack:
		boards = boot(stack, systems, panel, volume, before)
		paused(boards, before, sector, data, offset)
		request(boards, offset)
		end = dispatch(boards, offset, data)
		finish(boards, end, len(data))
	with ExitStack() as stack:
		after = completed(stack, systems, panel, boards)
	groups = (before, boards, after)
	return dict(resets=len(groups), serial=len(COMMANDS)+3, dispatched=len(TAIL), touches=1,
		masked_reads=len(boards[0].masked), sdio=sum(len(group[0].served) for group in groups),
		eeprom=sum(group[0].chip.access.total() for group in groups))
