"""Run a jog release, motion wait and position refresh in the full panel loop."""
from contextlib import contextmanager, ExitStack
from struct import pack
from unittest.mock import patch

import unicorn as uc

from board_link import PRINT_POLL, TIM2, TIM4, compare, link
from display_confirm import ACTIONS
from display_leveling import PAGE, UI
from display_mapping import POSITION as POINTER
from display_print_test import bits
from display_samples import TICKS
from display_targets_board import caption, interactive, press
from machine import require

ICONS = (0x487ac, 0x487bc, 0x487cc, 0x487f4, 0x48804, 0x48814, 0x48824, 0x4883c, 0x48850)
FORMATS = {0x48654: "", 0x487dc: "X%.2f", 0x487e4: "Y%.2f", 0x487ec: "Z%.2f"}
POS, REQUEST, AXIS, STEP = 0x20001ff0, 0x200027f0, 0x2000c628, UI+0x80


@contextmanager
def motion_ticks(board):
	"""Deliver real timer IRQs at a foreground watchdog call with moves pending."""
	cpu = board.u
	pc = board.entries["q5_watchdog_reload"]
	resume = None

	def pause(u, at, size, data):
		nonlocal resume
		if board.m.read(link.motor.COUNT):
			resume = at | 1
			u.emu_stop()

	run = cpu.emu_start

	def start(first, end, **limits):
		nonlocal resume
		run(first, end, **limits)
		if end:
			return  # An interrupt returned to the scheduler.
		while resume is not None:
			first = resume
			resume = None
			board.advance()
			# Execute the actual watchdog reload and the rest of the wait.
			run(first, 0, **limits)

	handle = cpu.hook_add(uc.UC_HOOK_CODE, pause, None, pc, pc)
	try:
		with patch.object(cpu, "emu_start", start):
			yield
	finally:
		cpu.hook_del(handle)


def request(boards, axis, sign):
	b = boards[-1]
	m = b.m
	head = m.read(ACTIONS+40, 1)
	require(m.read(ACTIONS+41, 1) == head and m.read(AXIS, 1) == axis)
	calls = b.visits["q5_ui_action"]
	x = 30 if sign > 0 else 265
	for sample in range(4):
		for board in boards:
			board.m.events.clear()
			if sample == 3:
				board.bus.release()
			else:
				board.bus.point(x, 60)
			before = board.m.read(TICKS)
			ticks = board.interrupts["systick_irq"]
			for _ in range(23):
				board.interrupt("systick_irq")
			board.respond()
			board.run_to_poll(board.resume)
			require(board.m.read(TICKS)-before == board.interrupts["systick_irq"]-ticks)
		compare(boards, ("jog", axis, sign, sample))
		require(m.read(POINTER+8, 1) == (sample in (1, 2)))
		require(b.visits["q5_ui_action"] == calls+(sample == 3))
	require(m.read(PAGE, 1) == 4 and not m.read(link.motor.COUNT))
	require(m.read(ACTIONS+2*head, 2) == 1005+axis)
	require(m.read(ACTIONS+40, 2) == 257*((head+1) % 20))


def coordinates(m, expected):
	for i, axis in enumerate("XYZ"):
		require(caption(m, AXIS+4+2*i) == f"{axis}{expected[i]:.2f}".encode())


def refresh(boards, expected):
	b = boards[-1]
	before = b.visits["q5_menu_04_refresh"]
	for cycle in range(5):
		for board in boards:
			m = board.m
			m.events.clear()
			for i in range(390):
				m.write(TIM4+16, 1, 2)
				board.interrupt("tim4_irq")
				if i % 4 == 3:
					board.interrupt("systick_irq")
			board.respond()
			board.run_to_poll(board.resume)
		compare(boards, ("position", cycle))
	require(b.visits["q5_menu_04_refresh"] == before+1)
	coordinates(b.m, expected)


def jog(boards, axis, sign, step, requested, planned, previous, report):
	b = boards[-1]
	m = b.m
	old = b.clock.count[TIM2]
	before = m.read(link.line.PLANNED+4*axis)
	request(boards, axis, sign)
	require(m.read(STEP) == bits(sign*step))
	require(m.read(REQUEST+4*axis) == requested & 0xffffffff)
	require(m.read(link.line.PLANNED+4*axis) == planned)
	require((b.clock.count[TIM2] > old) == (before != planned))
	require(b.uart[-1].endswith(report+b" E:0.0000\r\n"))
	# The release event draws the old position before the action runs.
	coordinates(m, previous)


def axes(boards):
	m = boards[-1].m
	zero = (0, 0, 0)
	coordinates(m, zero)
	for axis in (2, 0, 1):
		one = tuple(int(axis == i) for i in range(3))
		report = b"X:%.2f Y:%.2f Z:%.3f" % one
		jog(boards, axis, 1, 1, 400, 400, zero, report)
		require(m.cpu.mem_read(POS, 12) == pack("<3f", *one))
		jog(boards, axis, -1, 1, 0, 0, one, b"X:0.00 Y:0.00 Z:0.000")
		require(m.cpu.mem_read(POS, 12) == bytes(12))
		press(boards, 30, 160, 4)
		require(m.read(AXIS, 1) == (axis+1)%3)


def bottom(boards):
	m = boards[-1].m
	zero = (0, 0, 0)
	for step in (-10, 0.1):
		press(boards, 110, 160, 4)
		require(m.read(STEP) == bits(step))
	# A request below zero updates the signed counter but emits no steps.
	jog(boards, 2, -1, 0.1, -40, 0, zero, b"X:0.00 Y:0.00 Z:0.000")
	jog(boards, 2, 1, 0.1, 0, 40, zero, b"X:0.00 Y:0.00 Z:0.100")
	require(m.read(POS+8) == bits(0.1)-1)
	refresh(boards, (0, 0, 0.1))
	# The measured gap is just below 0.1. Its product with 400 steps/mm
	# truncates to 39. The serial report rounds the last step to 0.003.
	jog(boards, 2, -1, 0.1, -40, 1, (0, 0, 0.1), b"X:0.00 Y:0.00 Z:0.003")
	require(m.read(POS+8) == bits(0.0025))
	refresh(boards, zero)


def verify_board(sections, entries, raw=None, offsets=None):
	with interactive(sections, entries, raw, offsets, ICONS, FORMATS) as boards, ExitStack() as stack:
		press(boards, 110, 125, 31)
		press(boards, 180, 60, 4)
		for board in boards:
			stack.enter_context(motion_ticks(board))
		axes(boards)
		bottom(boards)
		b = boards[-1]
		require(b.visits["q5_relative_move"] == b.visits["q5_wait_motion"] == 9)
		require(b.interrupts["tim2_irq"] == b.clock.count[TIM2])
		press(boards, 265, 160, 31)
		press(boards, 265, 160, 1)
		return b.stages.count(PRINT_POLL)
