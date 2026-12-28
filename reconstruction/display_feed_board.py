"""Check both filament prompt sequences and the full-width progress strip."""
from struct import pack

from board_link import PRINT_POLL, TIM4, compare
from display_filament_board import ICONS, STRINGS, WINDOW, WAITING, SAVED, enter
from display_filament_dialog_test import MODE, START, COUNTER
from display_leveling import PAGE, UI
from display_network_linked import object_at, PanelPixels
from display_print_test import bits
from display_prompts import DIALOG
from display_shortcuts_board import poll
from display_targets_board import caption, interactive, press, TOOL
from machine import require
from thermal_linked_waits_test import value, ROOM, HOT
from thermal_pwm_test import SAMPLES
from uart import CONSOLE

ABOVE = 400
SCRIPTS = ("M115\n", "M105\n")
FORMATS = {**STRINGS, 0x2d580: SCRIPTS[0], 0x2d594: SCRIPTS[1]}
BAR, PERCENT = DIALOG+16, DIALOG+20


def refresh(boards, sample):
	b = boards[-1]
	before = b.visits["q5_dialog_refresh"]
	for cycle in range(5):
		for board in boards:
			m = board.m
			m.events.clear()
			m.write(SAMPLES, pack("<4H", sample, 13, ROOM, 27))
			for i in range(390):
				m.write(TIM4+16, 1, 2)
				board.interrupt("tim4_irq")
				if i % 4 == 3:
					board.interrupt("systick_irq")
			board.respond()
			board.run_to_poll(board.resume)
		compare(boards, ("filament", sample, cycle))
	require(b.visits["q5_dialog_refresh"] == before+1)


def prompt(m, retract, stage):
	require(m.read(PAGE, 1) == 21 and m.read(DIALOG, 1) == 7+4*retract+stage)
	slot = 0x2000aa84+4*retract+8*stage
	require(caption(m, DIALOG+6) == m.string(m.read(slot)))


def progress(m, retract, elapsed, percent):
	prompt(m, retract, 2)
	require(m.read(START+2*retract, 2) == 1 and m.read(MODE, 1) == retract+1)
	require(m.read(COUNTER+4*retract) == elapsed and m.read(PERCENT) == percent)
	bar = object_at(m, m.read(BAR, 2))
	require(m.read(bar+40) == percent and m.read(bar+48) == 0xff00)
	require(m.cpu.mem_read(bar, 8) == pack("<4h", 70, 90, 249, 109))
	# Compare the entire top row away from the percentage text.
	pixels = PanelPixels().apply(m.events)
	split = 180*percent//100
	require([pixels.pixel(70+x, 90) for x in range(180)] == [0x07e0]*split+[0xad55]*(180-split))


def start(boards, retract):
	b = boards[-1]
	m = b.m
	press(boards, 265 if retract else 30, 60, 21)
	prompt(m, retract, 0)
	require(m.read(WAITING+retract, 1) == 1 and m.read(TOOL) == bits(200))
	refresh(boards, ROOM)
	require(caption(m, DIALOG+8) == b"1 25/200")
	refresh(boards, HOT)
	require(199 < value(m, TOOL-4) < 200)
	prompt(m, retract, 0)
	refresh(boards, ABOVE)
	require(204 < value(m, TOOL-4) < 205 and not m.read(WAITING+retract, 1))
	prompt(m, retract, 1)
	press(boards, 100, 135, 21)
	require(m.read(DIALOG+2+retract, 1) == 1 and not m.read(MODE, 1))
	calls = b.visits["q5_dispatch_command"]
	refresh(boards, ABOVE)
	require(not m.read(DIALOG+2+retract, 1) and b.visits["q5_queue_filament"] == 1)
	progress(m, retract, 0, 0)
	queue = m.read(CONSOLE+16)
	tail = m.read(queue+100)
	script = SCRIPTS[retract].encode()
	require(m.read(queue+96) == (tail+len(script)) % 96)
	require(bytes(m.read(queue+(tail+i)%96, 1) for i in range(len(script))) == script)
	poll(boards)
	require(m.read(queue+96) == m.read(queue+100) and b.visits["q5_dispatch_command"] == calls+1)
	require((b"T:204.93 /200" if retract else b"FIRMWARE_NAME:") in b.uart[-1])


def complete(boards, retract):
	b = boards[-1]
	m = b.m
	for elapsed, percent in ((485, 49), (970, 97)):
		refresh(boards, ABOVE)
		progress(m, retract, elapsed, percent)
	refresh(boards, ABOVE)
	prompt(m, retract, 3)
	require(not m.read(MODE, 1) and not m.read(PERCENT) and not m.read(START))
	require(not m.read(COUNTER+4*retract))
	press(boards, 150, 135, 28)
	# Retract completion restores the previous target. Load completion
	# keeps the new target until Back or a subsequent cancellation.
	require(m.read(TOOL) == bits(145 if retract else 200) and m.read(SAVED) == bits(145))
	require(caption(m, WINDOW+2) == (b"T1 204/145" if retract else b"T1 204/200"))
	# An already warm tool skips the waiting prompt. Retraction goes
	# straight to the final prompt. Loading still allows cancellation.
	press(boards, 265 if retract else 30, 60, 21)
	prompt(m, retract, 3 if retract else 1)
	press(boards, 150 if retract else 210, 135, 28)
	require(m.read(TOOL) == bits(145) and b.visits["q5_queue_filament"] == 1)
	press(boards, 265, 160, 31)
	require(not m.read(SAVED))


def verify_board(sections, entries, raw=None, offsets=None):
	checks = 0
	for retract in (0, 1):
		with interactive(sections, entries, raw, offsets, ICONS, FORMATS) as boards:
			enter(boards)
			for b in boards:
				# Supply a one-second duration for the selected operation.
				b.m.write(UI+0xb8+4*retract, 1)
			start(boards, retract)
			complete(boards, retract)
			checks += boards[-1].stages.count(PRINT_POLL)
	return checks
