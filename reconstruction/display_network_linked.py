"""Check the panel through a simulated network status change and restart request."""
from display_panel_linked import Standalone, tap
from display_flash_linked import panel, SETTINGS
from display_leveling import MENU, PAGE, UI
from display_link_test import STATE, TEXT, FLAGS, REQUEST, CAPTION, LABEL
from display_qr_grid_test import GRID, SIZE
from display_prompts import DIALOG
from display_storage_test import MEMORY, POOL
from display_bus import COMMAND, DATA
from machine import FLASH, require

PORT, UART = 0x2000ba2c, 0x40013800
ICONS = SETTINGS+(0x544ac, 0x544bc, 0x4a7cc)
DATASET = {FLASH+0x54474: b"%s\0", FLASH+0x4a514: b"-\0", FLASH+0x26114: b"\0"}


class PanelPixels:
	"""Replay 9341 rectangle and cursor commands after panel setup."""
	def __init__(self):
		self.frame = [None]*(320*240)
		self.start = [0, 0]
		self.end = [319, 239]

	def apply(self, events):
		command = None
		for e in events:
			if e[:2] == ("write", COMMAND):
				command = e[3]
				data = []
				if command == 0x2c:
					x, y = self.start
			elif e[:2] == ("write", DATA):
				if command in (0x2a, 0x2b):
					data.append(e[3])
					axis = command-0x2a
					if len(data) == 2:
						self.start[axis] = data[0]*256+data[1]
					if len(data) == 4:
						self.end[axis] = data[2]*256+data[3]
				elif command == 0x2c:
					if 0 <= x < 320 and 0 <= y < 240:
						self.frame[320*y+x] = e[3]
					x += 1
					if x > self.end[0]:
						x = self.start[0]
						y += 1
						if y > self.end[1]:
							y = self.start[1]
		return self

	def pixel(self, x, y):
		return self.frame[320*y+x]


def check_pixels(m):
	pixels = PanelPixels().apply(m.events)
	matrix = bytes(m.cpu.mem_read(GRID, 441))
	require(set(matrix) == {0, 1})
	for x in range(126):
		for y in range(126):
			on = matrix[21*(x//6)+y//6]
			require(pixels.pixel(40+x, 55+y) == (0 if on else 0xffff), x, y, on, pixels.pixel(40+x, 55+y))
	return matrix


def object_at(m, handle):
	require(handle != 0)
	return MEMORY+m.read(POOL+20+6*handle, 2)


def status(m, resources, slot, enabled):
	button = object_at(m, m.read(REQUEST, 2))
	require(bool(m.read(button+28, 2) & 16) != enabled)
	caption = object_at(m, m.read(CAPTION, 2))
	label = object_at(m, m.read(caption+40, 2))
	require(m.string(label) == resources.labels[m.read(LABEL+4*slot)][:-1])


def frame(m):
	return bytes(e[3] for e in m.events if e[:2] == ("write", UART+4))


def open_network(pair):
	m = pair.machines[0]
	pair.write(UI+0x219, 1, 1)
	pair.write(0x20009088, b"Test-A\0")
	pair.write(0x20008878, b"Test-B\0")
	pair.write(0x20008898, b"Test-C\0")
	pair.write(0x200088d8, 1)
	pair.write(0x20009068, 14, 1)
	pair.write(STATE, 18, 1)
	pair.write(TEXT, b"Panel 23\0")
	tap(pair, 180, 125)
	require(m.read(PAGE, 1) == 12)
	tap(pair, 180, 160)
	require(m.read(PAGE, 1) == 22)
	tap(pair, 180, 160)
	require(m.read(PAGE, 1) == 23 and m.read(SIZE) == 21)


def exercise(pair):
	with panel(pair, ICONS, DATASET, orientation=0xee) as resources:
		m = pair.machines[0]
		open_network(pair)
		code = check_pixels(m)
		status(m, resources, 6, True)
		pair.write(PORT+20, UART)
		tap(pair, 260, 90)
		require(m.read(PAGE, 1) == 21 and m.read(DIALOG, 1) == 6)
		tap(pair, 210, 135)
		require(m.read(PAGE, 1) == 23 and m.read(FLAGS, 1) == 0 and not frame(m))
		require(check_pixels(m) == code)
		tap(pair, 260, 90)
		require(m.read(PAGE, 1) == 21 and m.read(DIALOG, 1) == 6)
		for machine in pair.machines:
			machine.banks[0x40000000][UART-0x40000000] = 0x80
		tap(pair, 100, 135)
		require(frame(m) == b"\xa5\x05\0\0\xfc")
		require(m.read(PAGE, 1) == 23 and m.read(FLAGS, 1) == 1)
		status(m, resources, 2, False)
		require(check_pixels(m) == code)
		tap(pair, 260, 90)
		require(m.read(PAGE, 1) == 23 and not frame(m))
		for state, label in ((16, 8), (17, 8), (0, 7), (18, 6)):
			pair.write(STATE, state, 1)
			pair.call("menu_23_refresh")
			require(m.read(FLAGS, 1) == 0 and m.read(FLAGS+2, 1) == state)
			# State 17 looks up an unassigned caption in this catalog.
			# The earlier caption remains visible and the button stays disabled.
			if state == 17:
				require(m.read(LABEL+12) == 0)
			status(m, resources, label, state == 18)
			require(pair.call("gui_pump", results=1, limit=9000000) == 1)
		pair.write(TEXT, b"\0")
		pair.call("menu_23_refresh")
		require(not m.read(FLAGS+1, 1))
		pair.write(TEXT, b"Panel 23B\0")
		pair.call("menu_23_refresh", limit=2500000)
		require(m.read(FLAGS+1, 1) == 1 and check_pixels(m) != code)
		pair.call("menu_23_refresh")
		require(not m.events)
		for page in (22, 12, 1):
			tap(pair, 265, 160)
			require(m.read(PAGE, 1) == page)
		require(m.read(MENU+0x32, 1) == 0 and pair.call("gui_pump", results=1) == 0)


def verify(pair):
	pair.reset()
	exercise(pair)


def self_test(sections, entries):
	full = Standalone(sections, entries)
	exercise(full)
	return full.count
