"""Verify the six status label requests at the mapped print poll on the home screen."""
from board_link import PRINT_POLL
from display_leveling import PAGE, UI
from display_network_linked import PanelPixels
from display_resource_index_linked import TEXT
from display_shapes import DRAW
from display_shortcuts_board import poll
from display_targets_board import interactive, press
from machine import require


ACTIVE = 0x2000954c
# Values >= 100 leave the file reader idle. A value of 1 with no file
# would reach end of file and clear the flag before the status check.
NO_READ = 100
ENABLE = UI+0xf4
KEYS = TEXT["main loop status"]
STRINGS = {key: "Status %03d" % (i+1) for i, key in enumerate(KEYS)}


def pixels(text):
	"""Decode only the generated 4 by 5 cells from the shared board fixture."""
	result = {}
	for i, char in enumerate(text):
		for y in range(5):
			mask = (((ord(char)-32)*5+y)*73+19) & 0xf0
			for x in range(4):
				result[232+5*i+x, 210+y] = 0xf800 if mask & (128 >> x) else 0
	return result


def display(boards, screen, enable, flags):
	b = boards[-1]
	m = b.m
	require(m.read(PAGE, 1) == screen)
	before = b.visits["q5_draw_text_at"]
	for board in boards:
		board.m.write(ENABLE, bytes((enable, *flags)))
		board.m.write(ACTIVE, NO_READ, 1)
	poll(boards)
	enabled = screen == 1 and enable == 1
	require(m.read(ACTIVE, 1) == (0 if enabled else NO_READ))
	visible = enabled and 1 in flags
	require(b.visits["q5_draw_text_at"]-before == int(visible))
	frame = PanelPixels().apply(m.events)
	actual = {(i%320, i//320): value for i, value in enumerate(frame.frame) if value is not None}
	expected = pixels(STRINGS[KEYS[flags.index(1)]]) if visible else {}
	require(actual == expected, screen, enable, flags, len(actual), len(expected))
	if enabled:
		require(m.read(DRAW+0x30) == m.read(UI+8))
		require(m.read(DRAW+0x34) == m.read(UI+4))


def verify_board(sections, entries, raw=None, offsets=None):
	require(len(KEYS) == 6 and len({tuple(pixels(s).values()) for s in STRINGS.values()}) == 6)
	with interactive(sections, entries, raw, offsets, (), STRINGS) as boards:
		for mask in range(64):
			display(boards, 1, 1, [1 if mask & (1 << i) else 0 for i in range(6)])
		for enable in (0, 1, 2):
			display(boards, 1, enable, [2, 255, 0, 1, 1, 0])
		for board in boards:
			board.m.write(ACTIVE, 0, 1)
			board.m.write(ENABLE, bytes(7))
		press(boards, 110, 125, 31)
		display(boards, 31, 1, [1]*6)
		return boards[-1].stages.count(PRINT_POLL)
