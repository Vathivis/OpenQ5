"""Check the settings reset dialog, button releases and the saved values."""
from struct import pack

from board_devices import STEPS, SAVED, CHANGE
from board_link import PRINT_POLL, compare
from display_flash_linked import SETTINGS
from display_leveling import MENU, PAGE
from display_network_linked import object_at
from display_prompts import DIALOG
from display_targets_board import caption, interactive, press
from display_wake_board import cycle
from machine import require

STRINGS = {0x26114: ""}
OFFSET, SLOT = 0x20001cd4, 0x7c5
DEFAULT = pack("<3f", 400, 400, 400)
DESKTOP, MIRROR = 0x2000cc06, 0x20009a28


def command(boards, line):
	for b in boards:
		b.send(line+b"\n")
	compare(boards, line)


def prompt(boards):
	press(boards, 180, 125, 12)
	press(boards, 265, 60, 21)
	m = boards[-1].m
	require(m.read(DIALOG, 1) == 15)
	require(caption(m, DIALOG+6) == m.string(m.read(0x2000aac8)))


def saved(b, steps, offset):
	require(b.m.cpu.mem_read(STEPS, 12) == steps == b.eeprom[3:15])
	value = pack("<f", offset)
	require(b.m.cpu.mem_read(OFFSET, 4) == value == b.eeprom[SLOT:SLOT+4])
	require(b.m.cpu.mem_read(MIRROR+SLOT, 4) == value)


def home(m):
	require(m.read(PAGE, 1) == 1 and m.read(MENU+50, 1) == 0)
	require(m.cpu.mem_read(MENU, 50) == b"\1"+bytes(49))


def dialog_sleep(boards):
	b = boards[-1]
	m = b.m
	prompt(boards)
	root = object_at(m, m.read(DESKTOP, 2))
	require(m.read(root+24, 2) == m.read(DIALOG+4, 2) != 0)
	cycle(boards, (100, 135), (1, 12, 21))
	# Menu clear removes the dialog. Menu back has no case for page 21.
	require(m.read(root+24, 2) == 0 and b.visits["q5_dialog_screen"] == 1)
	visits = b.visits["q5_dialog_event"]
	for x in (100, 210):
		press(boards, x, 135, 21)
		require(m.read(DIALOG, 1) == 15 and b.visits["q5_dialog_event"] == visits)
	require(b.visits["q5_factory_reset"] == b.visits["q5_nv_write"] == 0)


def verify_board(sections, entries, raw=None, offsets=None):
	with interactive(sections, entries, raw, offsets, SETTINGS, STRINGS) as boards:
		b = boards[-1]
		home(b.m)
		for line in (*CHANGE[:2], b"M665 I0.25"):
			command(boards, line)
		saved(b, SAVED, 0.25)
		image = bytes(b.eeprom)
		access = b.chip.access.copy()
		stores = b.visits["q5_settings_store"]
		prompt(boards)
		press(boards, 210, 135, 1)
		home(b.m)
		saved(b, SAVED, 0.25)
		require(bytes(b.eeprom) == image and b.chip.access == access)
		require(b.visits["q5_factory_reset"] == 0 and b.visits["q5_settings_store"] == stores)
		prompt(boards)
		press(boards, 100, 135, 1)
		home(b.m)
		saved(b, DEFAULT, 0)
		require(b.m.read(DIALOG, 1) == 16 and b.visits["q5_dialog_screen"] == 3)
		require(b.visits["q5_factory_reset"] == 1 and b.visits["q5_settings_store"] == stores+1)
		require(b"Configuration reset to defaults." in b.uart[-1])
		for address in range(SLOT, SLOT+4):
			for op in ("write", "read"):
				require(b.chip.access[op, address] > access[op, address])
		image = bytes(b.eeprom)
		polls = b.stages.count(PRINT_POLL)
	with interactive(sections, entries, raw, offsets, SETTINGS, STRINGS, image=image, fill=0xab) as boards:
		b = boards[-1]
		home(b.m)
		saved(b, DEFAULT, 0)
		require(b.eeprom == image and b.chip.access.total() == len(image))
		dialog_sleep(boards)
		saved(b, DEFAULT, 0)
		require(b.eeprom == image)
		return polls+b.stages.count(PRINT_POLL)
