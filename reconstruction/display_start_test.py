"""Check GUI startup, one-time desktop setup and calls through stored event tokens."""
from itertools import product
from random import Random
from struct import pack

from display_bus import lcd, DATA, PANEL
from display_dirty_test import DESKTOP, PENDING, A
from display_events import MESSAGE, ROOT, WATCHES, item
from display_lifecycle_test import FLAGS, WINDOWS
from display_shapes import DRAW, CLIP
from display_visible_test import GUI, ENABLE, CURRENT
from machine import require

IDS = 0x2000ae38
HANDLERS = (0x465ee, 0x549f8, 0x25960, 0x49514, 0x48f04, 0x52d54, 0x544cc,
	0x4c4a8, 0x53098, 0x53538, 0x54194, 0x5329c, 0x53c84, 0x53e68)


def widget_ids(pair):
	pair.reset(Random(0x395c8).randbytes(65536))
	pair.call("widget_ids_init")
	for i in range(100):
		require(pair.call("widget_id", results=1) == 0x800+i)
		pair.write(IDS+8*i+4, 1, 1)
	require(pair.call("widget_id", results=1) == 0)


def messages(pair):
	pair.reset()
	pair.call("desktop_init")
	for entry in HANDLERS:
		item(pair, 9, (11, 12, 31, 32), 0x08007001+entry, parent=1)
		for code, call in product((1, 20, 23, 34, 99), ("window_send", "window_deliver")):
			pair.write(MESSAGE, pack("<IhhI", code, 9, 0, A))
			pair.call(call, 9, MESSAGE)


def initialization(pair):
	for flags, allocated, prior in product((0, 1, 2, 8, 32, 0x81, 0x803, 0x1002, 0x2000),
			(0, 1), (0, 1, 2)):
		pair.reset()
		if allocated:
			require(pair.call("gui_calloc", 12, results=1) == 1)
		pair.write(FLAGS, flags, 2)
		pair.write(DESKTOP, prior, 2)
		pair.write(ROOT, 8, 2)
		pair.write(PENDING, 9, 2)
		pair.call("desktop_init")
		h = 1+allocated
		require(pair.original.read(CURRENT, 2) == h)
		require(pair.original.read(DESKTOP, 2) == h)
		require(pair.original.read(WINDOWS, 2) == 1)
		require(pair.original.read(WATCHES) == 0x2000cdc4)
		require(pair.original.read(0x2000cdc4) == 0x2000cdbc)
		require(pair.original.read(ENABLE, 1) == 1)
		pair.call("desktop_init")
		require(pair.original.read(WINDOWS, 2) == 1)
		pair.call("gui_pump", results=1)
		require(pair.original.read(PENDING, 2) == 0)


def start(pair):
	def init(m, *_):
		m.events.append(("init", m.read(DRAW, 72)))
		m.write(PANEL, 0x9341, 2)

	def fill(m, *args):
		m.events.append(("fill", *args, m.read(DRAW, 2), m.read(DRAW+2, 2), m.read(DRAW+12, 1)))

	pair.reset()
	with pair.intercept("lcd_init", "display_fill"):
		pair.mock("lcd_init", init)
		pair.mock("display_fill", fill)
		pair.call("draw_before_clear")
		pair.call("lcd_after_clear")
		pair.call("lcd_start", results=1)
		for mode in range(8):
			pair.write(DRAW+12, mode, 1)
			pair.write(DRAW, pack("<2H", 0x55aa, 0x1133))
			require(pair.call("draw_init", results=1) == 0)
			require(pair.original.events[-1][1:5] == (0, 0, 319, 239))
			require(pair.call("gui_init", results=1) == 0)
			require(pair.original.read(DRAW+16) == CLIP)
			require(pair.original.read(DRAW+72, 1) == 46)
			require(pair.original.read(DRAW+28) == 0x08052094)

	pair.reset()
	with lcd(pair), pair.intercept("lcd_init"):
		pair.mock("lcd_init", init)
		require(pair.call("gui_init", results=1, limit=4000000) == 0)
		# Compare the full ordered clear, including the reset of the controller window.
		require(sum(e[:3] == ("write", DATA, 2) for e in pair.original.events) >= 320*240)
		require(pair.call("gui_pump", results=1))
		require(not pair.call("gui_pump", results=1))


def verify(pair):
	widget_ids(pair)
	messages(pair)
	initialization(pair)
	start(pair)
