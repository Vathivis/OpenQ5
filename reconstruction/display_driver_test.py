"""Check LCD, widget and text callback slots and route window messages by token."""
from functools import partial
from itertools import product
from random import Random
from struct import pack

from display_events import MESSAGE, item
from display_leveling import menu_fixture
from machine import FLASH, require


TABLES = {
	0x395b8: "utf8_decode utf8_size utf8_encoded_size utf8_encode",
	0x4b094: "byte_decode byte_size byte_encoded_size byte_encode",
	0x59cd8: "bitmap_draw bitmap_width bitmap_height",
	0x705d0: "fixed_glyph fixed_width fixed_info fixed_has",
	0x71ed4: "bevel_out bevel_in bevel_out_rect bevel_in_rect bevel_bounds",
	0x72ba4: "border_out border_in border_out_rect border_in_rect border_bounds",
	0x72ec0: "display_pack display_expand display_mask display_bitmap display_hline display_vline "
		"display_fill display_get display_bounds display_put display_invert display_noop",
	0x72f48: "plain_out plain_in plain_out_rect plain_in_rect plain_bounds",
	0x7310c: "file_line_width file_line_length file_line_draw",
	0x73134: "draw_rgb565 color_expand"
}
for font in (0x691b4, 0x6d53c, 0x6ed4c, 0x70bfc):
	TABLES[font] = "proportional_glyph proportional_width proportional_info proportional_has"

# File offsets of the Thumb pointers loaded by the screen constructors.
WINDOWS = {
	0x25878: "menu_01_event", 0x26658: "dialog_event", 0x26e20: "menu_06_event",
	0x2ea08: "menu_03_event", 0x42aec: "menu_30_event", 0x46b90: "desktop_event",
	0x47b1c: "browser_event", 0x48798: "menu_04_event", 0x48e90: "menu_32_event",
	0x49474: "menu_12_event", 0x49abc: "menu_31_event", 0x49fec: "button_event",
	0x4a7ac: "menu_23_event", 0x4a8d0: "caption_event", 0x4ab88: "progress_event",
	0x4b8d8: "menu_05_event", 0x4c398: "menu_07_event", 0x4cc60: "menu_27_event",
	0x4d4b8: "menu_28_event", 0x51e9c: "menu_09_event", 0x52514: "menu_10_event",
	0x52cd0: "menu_08_event", 0x53030: "menu_13_event", 0x53298: "menu_14_event",
	0x534d0: "menu_15_event", 0x53b40: "menu_16_event", 0x53e44: "menu_17_event",
	0x540f0: "menu_18_event", 0x54488: "menu_22_event", 0x54964: "menu_24_event",
	0x552a4: "level_event", 0x55b6c: "menu_34_event", 0x562bc: "menu_33_event"
}


def token(pair, slot, name):
	address = FLASH+pair.offsets["q5_"+name]+1
	require(pair.original.read(FLASH+slot) == address, "Callback slot", hex(slot), name)
	return address


def methods(pair):
	for slot, methods in TABLES.items():
		for i, name in enumerate(methods.split()):
			token(pair, slot+4*i, name)
	token(pair, 0x5f104, "window_invalidate_child")
	token(pair, 0x6006c, "pointer_dispatch")
	rng = Random(0x5ecc0)
	for masked in (0, 1):
		ram = rng.randbytes(65536)
		pair.reset(ram)
		pair.call("display_noop", masked=masked)
		for m in pair.machines:
			require(m.cpu.mem_read(0x20000000, 0xf000) == ram[:0xf000] and not m.events)


def receive(name, m, p, *_):
	m.events.append((name, m.read(p), m.read(p+4, 2)))


def dispatch(pair):
	pair.reset()
	item(pair, 8, (0, 0, 20, 20), 0, parent=7)
	with pair.intercept(*WINDOWS.values()):
		for name in WINDOWS.values():
			pair.mock(name, partial(receive, name))
		for slot, name in WINDOWS.items():
			item(pair, 7, (0, 0, 25, 30), token(pair, slot, name))
			for action in ("window_deliver", "window_send", "window_input", "window_send_parent", "window_signal"):
				pair.write(MESSAGE, pack("<IhhI", 38, 0, 8, 2))
				pair.call(action, 8 if action == "window_send_parent" else 7,
					38 if action == "window_signal" else MESSAGE)
				require(pair.original.events == [(name, 38, 7)], name, action)


def browser(pair):
	# A release reaches the existing SD handler. File selection stops at
	# the dialog and folder selection stops at the page request.
	base, path = 0x2000212c, 0x2000957c
	names = path+100
	kind = names+1000
	pair.reset()
	item(pair, 1, (0, 30, 319, 239), token(pair, 0x47b1c, "browser_event"))
	pair.write(base+0xf2, 1, 2)
	services = {"window_valid": 1, "window_delete": 1, "display_clear": 0, "dialog_screen": 1, "browser_page": 0}
	with menu_fixture(pair, services):
		for reverse, row, folder, pressed in product((0, 1), range(5), (0, 1), (False, True)):
			pair.write(base+0xf0, bytes((0, reverse)))
			pair.write(base+24*row, 10+row, 2)
			slot = 4-row if reverse else row
			label = f"sample{slot}".encode()+ (b"/" if folder else b".gcode")
			pair.write(names+200*slot, label+b"\0")
			pair.write(kind+slot, folder, 1)
			pair.write(MESSAGE, pack("<IhhI", 38, 0, 10+row, 1 if pressed else 2))
			pair.call("window_deliver", 1, MESSAGE)
			m = pair.original
			if pressed:
				require(not m.events)
				continue
			require(m.string(path if folder else base+0x13c) == label)
			require(m.events == [("window_valid", 1), ("window_delete", 1), ("display_clear",),
				("browser_page",) if folder else ("dialog_screen", 1)])


def verify(pair):
	methods(pair)
	dispatch(pair)
	browser(pair)
