"""Check the first version 2 status draw and the idle state before the QR grid."""
from contextlib import contextmanager, ExitStack

import unicorn as uc

from board_link import PRINT_POLL
from display_identifier_board import ICONS, STRINGS, LOWER, packet, enter, periodic, large
from display_qr_grid_test import GRID, WORDS, SIZE, COUNT
from display_qr_test import VERSION, check_parity
from display_targets_board import interactive
from machine import require

BASE, END = GRID-128, WORDS+44
HEAD, TOTAL, MOVES = 0x20000ce4, 0x20000cf8, 0x20000ce0


@contextmanager
def observe(machine, entries):
	"""Take read-only snapshots at entry to placement and to masking."""
	captures = []
	u = machine.cpu

	def mark(cpu, pc, width, name):
		captures.append((name, bytes(cpu.mem_read(BASE, END-BASE))))

	with ExitStack() as stack:
		for name in ("q5_qr_place", "q5_qr_mask"):
			at = entries[name]
			handle = u.hook_add(uc.UC_HOOK_CODE, mark, name, at, at)
			stack.callback(u.hook_del, handle)
		u.ctl_flush_tb()
		yield captures
	u.ctl_flush_tb()


def project(before, size, words):
	"""Walk vertical pairs independently of the ARM direction counters."""
	image = bytearray(before)
	stores = []
	right = size-1
	rows = range(size-1, -1, -1)
	while right >= -6:
		if right == 6:
			right -= 1
		for y in rows:
			for x in (right, right-1):
				address = GRID+21*x+y
				require(BASE <= address < SIZE)
				if image[address-BASE] & 0x20:
					continue
				bit = len(stores)
				color = 2*((words[bit//8] >> (7-bit%8)) & 1)
				stores.append((address, color))
				image[address-BASE] = color
				if len(stores) == 8*len(words):
					return bytes(image), stores
		right -= 2
		rows = rows[::-1]
	raise AssertionError("Unexpected placement extent")


def check(captures, version):
	(start, before), (end, after) = captures
	require((start, end) == ("q5_qr_place", "q5_qr_mask"))
	size, count = (21, 26) if version == 1 else (25, 44)
	require(int.from_bytes(before[SIZE-BASE:SIZE-BASE+4], "little") == size)
	require(int.from_bytes(before[COUNT-BASE:COUNT-BASE+4], "little") == count)
	words = before[WORDS-BASE:WORDS-BASE+count]
	check_parity(words, 7 if version == 1 else 10)
	estimate, stores = project(before, size, words)
	require(estimate == after)
	positions = [address-GRID for address, _ in stores]
	if version == 1:
		require((len(set(positions)), min(positions), max(positions)) == (208, 9, 440))
		require(before[:128] == after[:128])
	else:
		require((len(set(positions)), min(positions), max(positions)) == (324, -36, 528))
		require(all(p >= 0 for p in positions[:321]) and all(p < 0 for p in positions[321:]))
		require(len(set(positions[321:])) == 31)
		require(min(positions)+GRID == HEAD)
		require(before[:HEAD-BASE] == after[:HEAD-BASE])
		require(before[HEAD-BASE:HEAD-BASE+4] != after[HEAD-BASE:HEAD-BASE+4])
		require(before[TOTAL-BASE:TOTAL-BASE+4] != after[TOTAL-BASE:TOTAL-BASE+4])
	return stores


def verify_board(sections, entries, raw=None, offsets=None):
	with interactive(sections, entries, raw, offsets, ICONS, STRINGS) as boards, ExitStack() as stack:
		b = boards[-1]
		m = b.m
		traces = [stack.enter_context(observe(unit.m, unit.entries)) for unit in boards]
		require(m.read(MOVES) == m.read(HEAD) == m.read(TOTAL) == 0)
		packet(boards, LOWER)
		enter(boards)
		require(m.read(VERSION) == 2 and traces[0] == traces[-1])
		check(traces[-1], 2)
		before, after = [data[:128] for _, data in traces[-1]]
		require(sum(x != y for x, y in zip(before, after)) == 16)
		require(m.cpu.mem_read(BASE, 128) == after and not m.read(MOVES))
		large(m, 15)
		# A cached refresh must not place any further bits. Leave the
		# observed state intact. Do not send a motion command after it.
		periodic(boards)
		require(all(len(t) == 2 for t in traces) and b.visits["q5_qr_encode"] == 1)
		require(not b.visits["q5_relative_move"] and not b.interrupts["tim2_irq"])
		require(m.cpu.mem_read(BASE, 128) == after and not m.read(MOVES))
		return b.stages.count(PRINT_POLL)
