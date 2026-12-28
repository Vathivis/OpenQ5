"""Check the cold filament controls, their cancel buttons and panel wake."""
from board_link import PRINT_POLL
from display_leveling import MENU, PAGE, UI
from display_network_linked import object_at
from display_print_test import bits
from display_prompts import DIALOG
from display_settings_board import command, DESKTOP, home
from display_targets_board import caption, interactive, press, TOOL
from display_wake_board import cycle, ENABLED
from machine import FLASH, require

ICONS = (0x4d4c0, 0x4d4cc, 0x4d4d8, 0x4d500, 0x4d510)
STRINGS = {0x4d4e8: "", 0x4d4f4: "T%d %d/%d", 0x26114: "", 0x26748: "%d %d/%d"}
WINDOW, PENDING, WAITING = 0x2000c89c, 0x2000288d, 0x2000c898
SAVED, SELECT = UI+104, UI+108
FILAMENT, TOOLS, HOME = FLASH+0x4cd35, FLASH+0x49515, FLASH+0x24f79


def children(m):
	"""Return each desktop child's handle and callback in sibling order."""
	desktop = object_at(m, m.read(DESKTOP, 2))
	child = m.read(desktop+24, 2)
	result = {}
	while child:
		require(child not in result)
		window = object_at(m, child)
		result[child] = m.read(window+16)
		child = m.read(window+26, 2)
	return tuple(result.items())


def enter(boards):
	b = boards[-1]
	m = b.m
	command(boards, b"M104 S145")
	require(m.read(TOOL) == bits(145) and not m.read(SAVED))
	press(boards, 110, 125, 31)
	press(boards, 110, 160, 28)
	require(m.cpu.mem_read(MENU, 3) == bytes((1, 31, 28)))
	require(m.read(SAVED) == bits(145) and m.read(SELECT, 1) == 0)
	require(not m.read(WAITING, 2) and caption(m, WINDOW+2) == b"T1 0/145")
	require(children(m) == ((m.read(WINDOW, 2), FILAMENT),))


def cancel(boards, retract):
	b = boards[-1]
	m = b.m
	target = m.read(UI+0xb0+4*retract)
	require(target == 200)
	press(boards, 265 if retract else 30, 60, 21)
	require(m.read(DIALOG, 1) == (11 if retract else 7))
	require(caption(m, DIALOG+6) == m.string(m.read(0x2000aa84+4*retract)))
	require(caption(m, DIALOG+8) == b"" and m.read(PENDING, 1) == 1)
	require(m.read(WAITING+retract, 1) == 1 and m.read(TOOL) == bits(target))
	require(m.read(UI+64) == bits(target) and m.read(SAVED) == bits(145))
	press(boards, 150, 135, 28)
	# The menu draws first. Cancel then restores the target, leaving
	# the old caption until the next tool selection or refresh.
	require(m.read(TOOL) == m.read(SAVED) == bits(145))
	require(caption(m, WINDOW+2) == b"T1 0/200")
	require(m.read(WAITING+retract, 1) == 1)
	before = b.visits["q5_menu_28_refresh"]
	press(boards, 30, 160, 28)
	require(b.visits["q5_menu_28_refresh"] == before+1)
	require(m.read(SELECT, 1) == 0 and caption(m, WINDOW+2) == b"T1 0/145")


def wake(boards):
	b = boards[-1]
	m = b.m
	first = m.read(WINDOW, 2)
	before = b.visits["q5_menu_28"]
	cycle(boards, (265, 160), (1, 31, 28))
	for board in boards:
		board.m.write(ENABLED, 0, 1)
	second = m.read(WINDOW, 2)
	require(b.visits["q5_menu_28"] == before+1 and first != second)
	# Menu clear omits page 28. Menu back adds a second window on wake.
	require(children(m) == ((first, FILAMENT), (second, FILAMENT)))
	require(caption(m, WINDOW+2) == b"T1 0/145" and m.read(WAITING, 2) == 0x101)
	press(boards, 265, 160, 31)
	require(m.read(TOOL) == bits(145) and not m.read(SAVED))
	require(children(m) == ((first, FILAMENT), (second, TOOLS)))
	press(boards, 265, 160, 1)
	home(m)
	require(children(m) == ((first, FILAMENT), (second, HOME)))
	require(b.visits["q5_queue_filament"] == 0)


def verify_board(sections, entries, raw=None, offsets=None):
	with interactive(sections, entries, raw, offsets, ICONS, STRINGS) as boards:
		enter(boards)
		for retract in (0, 1):
			cancel(boards, retract)
		wake(boards)
		return boards[-1].stages.count(PRINT_POLL)
