"""Check every navigation ID, event priority, capture and pointer scheduling."""
from itertools import product
from random import Random
from struct import pack

from display_bus import lcd, PANEL
from display_events import item, tree
from display_images import callbacks
from display_letters import text_fixture
from display_leveling import MENU, UI, menu_fixture
from display_mapping import BUFFER
from display_shapes import CLIP, MODE
from machine import require

KEYS, FOCUS = 0x2000cdac, 0x2000cc0c
REPAINT, ENABLE = 0x2000cc02, 0x2000cbfc
UPDATE, POLL, INPUT = 0x2000cc1c, 0x2000ce40, 0x2000ce44
PAGES = (*range(1, 11), *range(12, 19), 22, 23, 24, 27, 28, 29, 30, 31, 32, 33, 34)
OPEN = {number: "level_screen" if number == 29 else f"menu_{number:02d}" for number in PAGES}
CLOSE = {number: f"menu_close_{number:02d}" for number in (*PAGES, 21) if number != 28}


def pages(pair):
	pair.reset(Random(0x2dc54).randbytes(65536))
	services = {name: 0 for name in OPEN.values()}
	services.update(text_background=1, window_valid=1, window_delete=1, gui_pump=0, display_clear=0)
	with menu_fixture(pair, services) as result:
		for valid in (0, 1):
			result["window_valid"] = valid
			for i in range(256):
				pair.write(MENU+0x32, 2, 1)
				pair.write(MENU+2, i, 1)
				pair.call("menu_clear")
				require(pair.original.read(MENU+0x34, 1) == i)
				events = pair.original.events
				require(any(e[0] == "window_delete" for e in events) == (valid and i in CLOSE))
				if i in CLOSE:
					pair.call(CLOSE[i])
				pair.write(MENU+0x32, 3, 1)
				pair.call("menu_back")
				require(pair.original.events == ([(OPEN[i],)] if i in OPEN else []))
		for depth in (0, 128, 255):
			pair.write(MENU+0x32, depth, 1)
			pair.call("menu_back")
			require(not pair.original.events)


def clear(pair):
	pair.reset()
	pair.write(CLIP, pack("<4h", 1, 2, 6, 8))
	with lcd(pair), text_fixture(pair) as (_, passes):
		for panel, mode, n in product((0x8989, 0x9341), range(8), (0, 1, 2)):
			pair.write(PANEL, panel, 2)
			pair.write(MODE, mode, 1)
			passes[0] = n
			pair.call("display_clear")
			require(pair.original.read(MODE, 1) == mode)


def dispatch(pair):
	def pending(m, *_):
		m.events.append(("paint",))
		m.write(REPAINT, m.read(REPAINT, 2)-1, 2)

	def count(name, slot):
		def run(m, *_):
			value = m.read(slot)
			m.events.append((name, value))
			if value:
				m.write(slot, value-1)
			return int(value > 0)
		return run

	def key(m, msg, *_):
		m.events.append(("key", m.read(msg), m.read(msg+4, 2), m.read(m.read(msg+8), 8)))

	pair.reset()
	for h in (0, 1, 0xfffe):
		pair.write(0x2000cc06, h, 2)
		pair.call("desktop_handle", results=1)
	ops = {"poll": count("poll", BUFFER), "update": count("update", BUFFER+4), "input": count("input", BUFFER+8)}
	with callbacks(pair, {**ops, "key": key}) as cb, pair.intercept("paint_pending"):
		item(pair, 3, (0, 0, 319, 239), cb["key"])
		pair.mock("paint_pending", pending)
		for h, press, keycode in product((0, 3), (0, 1, 2), (0, 41, 0x8123)):
			pair.write(FOCUS, h, 2)
			pair.call("key_send", keycode, press, results=1)
			for count_left in (0, 1, 5):
				pair.write(KEYS, pack("<4I", keycode, press, count_left, 0))
				pair.call("key_dispatch", results=1)
		for poll, pointer, keys, paint, enabled in product((0, 2), (0, 2), (0, 1, 4), (0, 3), (0, 1)):
			for name in ("gui_dispatch", "gui_pump"):
				pair.write(POLL, cb["poll"] if poll else 0)
				pair.write(UPDATE, cb["update"] if enabled else 0)
				pair.write(INPUT, cb["input"] if pointer else 0)
				pair.write(BUFFER, pack("<III", poll, 5, pointer))
				pair.write(KEYS, pack("<4I", 17, 1, keys, 0))
				pair.write(REPAINT, paint, 2)
				pair.write(ENABLE, enabled, 1)
				worked = pair.call(name, results=1)
				require(worked == bool((poll and name == "gui_pump") or pointer or keys or (paint and enabled)))

	pair.reset()
	with tree(pair):
		for pressed in (1, 0):
			pair.write(BUFFER, pack("<iiB3x", 20, 30, pressed))
			pair.call("touch_store", BUFFER)
			require(pair.call("gui_pump", results=1) == 1)
			require([e[1] for e in pair.original.events if e[0] == "message"] == [17, 12, 13, 13])
			require(pair.call("gui_pump", results=1) == 0)


def verify(pair):
	pages(pair)
	clear(pair)
	dispatch(pair)
