"""Exercise the extrusion menu with the real input path and a cold virtual tool."""
from board_link import PRINT_POLL
from display_extrude_test import WINDOW, CHOICE, STEP, SPEED, TOTAL
from display_leveling import MENU
from display_print_test import bits
from display_targets_board import caption, interactive, press
from machine import require

ICONS = (0x4c3a0, 0x4c3ac, 0x4c3b8, 0x4c3e0, 0x4c3f4, 0x4c408,
	0x4c41c, 0x4c430, 0x4c444, 0x4c45c, 0x4c46c)
STRINGS = {
	0x4c3c8: "", 0x4c3d4: "", 0x4c47c: "T%d", 0x4c484: "E%d %d",
	0x4c490: "E%d %dcm", 0x4c49c: "E%d %dm",
}
E_STEPS, ACTIVE, MINIMUM = 0x20001fb0, 0x20001748, 0x2000a4a8


def verify_board(sections, entries, raw=None, offsets=None):
	with interactive(sections, entries, raw, offsets, ICONS, STRINGS) as boards:
		b = boards[-1]
		m = b.m
		press(boards, 110, 125, 31)
		press(boards, 110, 60, 7)
		require(m.read(MINIMUM) == bits(150) and m.read(m.read(ACTIVE)+56) == bits(0))
		require(m.read(STEP, 1) == 5 and m.read(SPEED, 1) == 1)
		require(caption(m, WINDOW+2) == b"T0" and caption(m, WINDOW+4) == b"E1 0")
		commands = b.visits["q5_probe_move"]
		waits = b.visits["q5_wait_motion"]
		for x, y, step, speed, total in (
			(30, 60, 5, 1, 5), (110, 160, 10, 1, 5), (180, 160, 10, 10, 5),
			(265, 60, -10, 10, -5), (110, 160, 1, 10, -5), (180, 160, 1, 20, -5),
			(30, 60, 1, 20, -4), (30, 160, 1, 20, 0), (180, 160, 1, 1, 0),
			(265, 60, -1, 1, -1), (30, 60, 1, 1, 0), (110, 160, 5, 1, 0),
		):
			move = y == 60
			press(boards, x, y, 7, 1008 if move else None)
			require(m.read(STEP, 1) == step & 255 and m.read(SPEED, 1) == speed)
			require(m.read(CHOICE, 1) == 0 and m.read(TOTAL) == total & 0xffffffff)
			require(caption(m, WINDOW+4) == f"E1 {total}".encode())
			# The panel counts the request. The movement code rejects cold
			# extrusion and reports the unchanged planned position.
			commands += move
			waits += move
			require(b.visits["q5_probe_move"] == commands and b.visits["q5_wait_motion"] == waits)
			require(m.read(E_STEPS) == 0)
			if move:
				require(b.uart[-1].endswith(b" E:0.0000\r\n"))
		press(boards, 265, 160, 31)
		press(boards, 265, 160, 1)
		require(m.read(MENU+50, 1) == 0)
		return b.stages.count(PRINT_POLL)
