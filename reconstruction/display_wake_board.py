"""Exercise display sleep and wake through the reset and poll boundaries."""
from board_link import PRINT_POLL, compare
from display_bus import DATA, PANEL
from display_confirm import ACTIONS
from display_flash_linked import SETTINGS
from display_leveling import MENU, PAGE, UI
from display_mapping import CAL, POSITION
from display_samples import TICKS, WAKE, IDLE, SLEEP
from display_targets_board import FAN, FORMATS, SPEED, caption, interactive, press
from machine import require

ENABLED, DELAY = UI+0x1ee, UI+0x1f0
SET, CLEAR, LIGHT = 0x40011410, 0x40011414, 1 << 13
IDENTIFY = (0xa55a, 0xffff, 0, 0, 0x93, 0x41)


def advance(boards, ticks, point=None, lights=()):
	before = boards[-1].m.read(TICKS)
	for b in boards:
		m = b.m
		m.events.clear()
		if point is None:
			b.bus.release()
		else:
			b.bus.point(*point)
		for _ in range(ticks):
			b.interrupt("systick_irq")
		if SET in lights:
			m.feed(DATA, IDENTIFY)
		b.respond()
		b.run_to_poll(b.resume)
	compare(boards, ("sleep", ticks, point))
	b = boards[-1]
	m = b.m
	require(m.read(TICKS) == before + ticks)
	require(m.read(IDLE) == 0 and not m.read(WAKE, 1))
	require(not m.read(POSITION+8, 1))
	require(sum(e[0] == "touch" for e in m.events) == 16)
	changes = [e[1] for e in m.events if e[0] == "write" and e[1] in (SET, CLEAR) and e[-1] & LIGHT]
	require(tuple(changes) == lights, changes)
	require(m.read(PANEL, 2) == 0x9341)
	require(not m.inputs.get(DATA))
	reads = tuple(e[-1] for e in m.events if e[0] == "read" and e[1] == DATA)
	require(reads == (IDENTIFY if SET in lights else ()), reads)


def cycle(boards, xy, path):
	b = boards[-1]
	m = b.m
	calibration = m.cpu.mem_read(CAL, 16)
	actions = b.visits["q5_ui_action"]
	wake = b.visits["q5_wake_display"]
	init = b.visits["q5_gui_init"]
	back = b.visits["q5_menu_back"]

	def check_path():
		require(m.read(PAGE, 1) == path[-1] and m.read(MENU+50, 1) == len(path)-1)
		require(m.cpu.mem_read(MENU, len(path)) == bytes(path))
		require(m.cpu.mem_read(CAL, 16) == calibration and b.visits["q5_ui_action"] == actions)

	check_path()
	for b in boards:
		b.m.write(ENABLED, 1, 1)
		b.m.write(DELAY, 1)
	advance(boards, 999-m.read(TICKS)%1000)
	require(m.read(SLEEP, 1) == 0)
	advance(boards, 1, lights=(CLEAR,))
	require(m.read(SLEEP, 1) == 1)
	advance(boards, 23)
	require(m.read(SLEEP, 1) == 1 and b.visits["q5_wake_display"] == wake)
	check_path()
	# The first valid sample wakes the panel without activating the button.
	advance(boards, 23, xy, (CLEAR, SET))
	require(m.read(SLEEP, 1) == 0 and b.visits["q5_wake_display"] == wake+1)
	require(b.visits["q5_gui_init"] == init+1 and b.visits["q5_menu_back"] == back+1)
	require(m.cpu.mem_read(ACTIONS, 42) == bytes(42))
	check_path()
	advance(boards, 23)
	check_path()


def verify_board(sections, entries, raw=None, offsets=None):
	with interactive(sections, entries, raw, offsets, SETTINGS+FAN, FORMATS) as boards:
		cycle(boards, (180, 125), (1,))
		press(boards, 180, 125, 12)
		press(boards, 30, 60, 8)
		press(boards, 110, 160, 8, 1052)
		require(boards[-1].m.read(ACTIONS+40, 2) == 0x0101)
		cycle(boards, (265, 160), (1, 12, 8))
		require(boards[-1].m.read(SPEED, 1) == 128 and caption(boards[-1].m, 0x2000c462) == b"128")
		press(boards, 265, 160, 12)
		press(boards, 265, 160, 1)
		return boards[-1].stages.count(PRINT_POLL)
