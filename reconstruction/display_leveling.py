"""Check menu operations with synthetic handles, titles, label pointers and buttons."""
from contextlib import contextmanager
from itertools import product
from random import Random
from struct import pack

from display_events import MESSAGE
from display_images import stack
from machine import require

UI, LEVEL, MENU, PAGE = 0x2000a22c, 0x20002300, 0x2000c1c0, 0x2000288e
TITLE = 0x20004000
MENU_SERVICES = {
	"text_background": 1, "text_foreground": 1, "display_clear": 0, "menu_title": 0,
	"draw_text_at": 3, "window_create": 7, "button_create": 8, "set_label": 2,
	"button_background": 3, "button_foreground": 3, "button_image": 3, "button_bitmap": 5,
	"window_valid": 1, "window_delete": 1, "gui_pump": 0, "menu_back": 0, "dialog_screen": 1,
	"menu_34": 0, "menu_33": 0, "queue_home": 1
}


def service(name, count, results):
	def record(m, *args):
		values = (*args[:count], *stack(m, max(0, count-4)))
		m.events.append((name, *values))
		if name in results:
			return results[name]
		if name.endswith("_create"):
			return sum(e[0].endswith("_create") for e in m.events)
		return 0
	return record


@contextmanager
def menu_fixture(pair, services=MENU_SERVICES):
	results = {"window_valid": 1, "menu_title": TITLE}
	pair.write(TITLE, b"Test screen\0")
	with pair.intercept(*services):
		for name, count in services.items():
			pair.mock(name, service(name, count, results))
		yield results


def release(pair, name, handle, code=0x26, action=2):
	pair.write(MESSAGE, pack("<IHhI", code, 1, handle, action))
	pair.call(name, MESSAGE)


def verify(pair):
	rng = Random(0x54bda)
	pair.reset(rng.randbytes(65536))
	with menu_fixture(pair) as result:
		for auto, count, labels, old in product((0, 1, 2), (0, 3, 4, 5, 6), (0, 1), (12, 29)):
			pair.write(MENU+0x32, 2, 1)
			pair.write(MENU+2, old, 1)
			pair.write(UI+0xc1, bytes((auto, count)))
			pair.write(UI+0x1ed, labels, 1)
			pair.write(LEVEL, bytes(0x140))
			pair.call("level_screen")
			require(pair.original.read(PAGE, 1) == 29)
			require(pair.original.read(MENU+0x32, 1) == 2+(old != 29))
			events = pair.original.events
			require(sum(e[0] == "button_create" for e in events) == (8 if auto == 1 else min(5, max(3, count))+1))
			require(any(e[0] == "set_label" for e in events) == bool(labels))
			for slot in ((8, 0xf8) if auto == 1 else (0x20, 0x38, 0x50)):
				pair.write(LEVEL+2, 0, 1)
				release(pair, "level_event", pair.original.read(LEVEL+slot, 2))
				if auto == 1:
					require(pair.original.events[-1] == ("dialog_screen", 17))
				else:
					require(pair.original.read(LEVEL, 1) == slot//24)
		for index in range(13):
			pair.write(LEVEL+8+24*index, index+2, 2)
		for handle, repeat, valid in product(range(1, 16), (0, 1, 2), (0, 1)):
			result["window_valid"] = valid
			pair.write(LEVEL+2, repeat, 1)
			release(pair, "level_event", handle)
			if handle in (2, 12):
				require(pair.original.events[-1] == ("dialog_screen", 19 if repeat == 1 else 17))
			for code, action in ((0x26, 0), (0x26, 1), (0x25, 2), (0x27, 2)):
				release(pair, "level_event", handle, code, action)
				require(not pair.original.events)
