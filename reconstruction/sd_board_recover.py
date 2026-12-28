"""Accept a second recovery request on the same board after a read fault."""
from contextlib import ExitStack
from struct import pack

from unicorn import arm_const as arm

from board_link import TIM2, TIM4
from display_leveling import PAGE
from display_panel_linked import HOME_KEYS, HOME_SMALL, image_counts
from display_print_test import PRINT
from display_reset_board import touch
from machine import require
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import call, scratch
from sd_board_cancel import failed_read, prompt, reject, saved
from sd_board_complete import completed, dispatch, foreground
from sd_board_devices import EMPTY
from sd_board_irq import END
from sd_board_mount import COMMANDS, compare, models, send
from sd_board_resume import CHAIN, DONE, FAN, JOB, TAIL, prepare
from sd_board_select import OK
from sd_board_touch import JobPanel, request, waiting
from sd_browser_event import SELECTED
from sd_files import FILE, POSITION
from sd_init import command_list
from sd_position import ACTIVE, AXES, MOUNTED, OFFSET, RECORD
from sd_reopen import STATUS


def ready(boards, data):
	# A successful reply needs a valid handle and the job length. Open the
	# selected file on a separate frame and supply just the measured length.
	with scratch(boards):
		m = call(boards, 0, "file_open", FILE, SELECTED, 1)
		require(m.read(FILE) == m.read(LOCKS) == VOLUME and not m.read(POSITION))
		require(m.read(FILE+12) == len(data) and not m.read(FILE+0x45c))
	for board in boards:
		require(board.m.string(SELECTED) == JOB and not board.m.read(FILE+MOUNTED, 1))
		board.m.write(FILE+0x45c, board.m.read(FILE+12))
		board.next_answer = 1
	compare(boards, "selected recovery file")


def accept(boards, before, data, offset):
	ready(boards, data)
	start = len(boards[0].disk.transfers)
	first_command = len(boards[0].card.commands)
	touch(boards, *OK, 6)
	compare(boards, "retry accepted")
	for board, old in zip(boards, before, strict=True):
		m, vol = board.m, board.volume
		require(board.answers == [0, 1] and board.next_answer is None)
		require(not board.u.reg_read(arm.UC_ARM_REG_PRIMASK))
		require(m.read(FILE+12) == m.read(FILE+0x45c) == len(data))
		require(m.read(FAN, 1) == 84 and not m.read(FILE+MOUNTED, 1))
		require(m.cpu.mem_read(AXES, 16) == pack("<4f", 1, 2, 1, 1))
		waiting(board, 6, offset)
		left, right = (vol.data+(cluster-2)*vol.size for cluster in CHAIN)
		expected = [*range(left, left+vol.size), vol.first, right, left+vol.size-1]
		require(board.masked == expected and board.disk.blocks == old.disk.blocks)
		require(board.disk.transfers[start:] == [(False, n, 1, False) for n in expected])
		require(command_list(e for e in m.events if e[0] == "write") == board.card.commands[first_command:])
		require(len(board.served) == start and board.served.count(2) == 1)
	require(boards[-1].visits["q5_resume_position"] == boards[-1].visits["q5_resume_print"] == 1)
	image_counts(boards[0].m, len(HOME_KEYS+HOME_SMALL), 6, 78*104)
	send(boards, b"M114\n")
	require(b"Z:1.000" in boards[0].uart[-1])
	image_counts(boards[0].m, len(HOME_KEYS+HOME_SMALL), 6, 0)


def finish(boards, first, length):
	access = boards[0].chip.access.copy()
	access["write", 0x44c] += 1
	foreground(boards, b"EOF after recovery retry")
	for board in boards:
		m, vol = board.m, board.volume
		require(m.read(RECORD, 1) == board.eeprom[0x44c] == 0xa9 and board.chip.access == access)
		require(board.uart[-1] == DONE and not m.read(FILE+ACTIVE, 1) and not m.read(STATUS, 1))
		require(m.read(PAGE, 1) == 5 and m.read(PRINT+5, 1) == 1)
		require(m.read(POSITION) == m.read(FILE+OFFSET) == length and m.read(LOCKS) == VOLUME)
		require(board.clock.count[TIM2] and board.clock.count[TIM4])
		want = [(False, vol.root), (True, vol.root), (False, vol.first), (True, vol.first),
			(True, vol.first+vol.width), (True, vol.base+1)]
		require(board.disk.transfers[first:] == [(write, n, 1, False) for write, n in want])
		flags = [END]*(len(board.disk.transfers)-len(board.masked))
		flags[board.failure] = 2
		require(board.served == flags and not board.pending and not board.suspended)
		require(board.disk.blocks[vol.root][32] == 0xe5)
		require(board.disk.blocks[vol.first] == board.disk.blocks[vol.first+vol.width] == vol.blocks[vol.first])
		for cluster in CHAIN:
			for i in range(vol.size):
				sector = vol.data+(cluster-2)*vol.size+i
				require(board.disk.blocks[sector] == vol.blocks[sector])
	require(boards[-1].visits["q5_sdio_irq"] == len(boards[-1].served))


def verify(sections, entries, raw=None, offsets=None):
	systems = list(models(sections, entries, raw, offsets))
	panel = JobPanel(sections, entries)
	panel.extra.update(EMPTY)
	volume, data, offset = prepare(90000, 2, 2048)
	before, sector = saved(systems, panel, volume)
	with ExitStack() as stack:
		boards = prompt(stack, systems, panel, before, sector)
		failed_read(boards)
		reject(boards)
		accept(boards, before, data, offset)
		request(boards, offset)
		first = dispatch(boards, offset, data)
		finish(boards, first, len(data))
	with ExitStack() as stack:
		after = completed(stack, systems, panel, boards)
	groups = before, boards, after
	return dict(resets=len(groups), serial=len(COMMANDS)+4, touches=3, probes=boards[0].probes,
		answers=boards[0].answers, dispatched=len(TAIL), masked=len(boards[0].masked),
		sdio=sum(len(g[0].served) for g in groups), eeprom=sum(g[0].chip.access.total() for g in groups))
