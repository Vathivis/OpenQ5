"""Check button states, image selection, caption painting and the single pending key."""
from contextlib import contextmanager
from itertools import product
from struct import pack, unpack

from display_assets_test import BUFFER, IMAGE, PIXELS
from display_bus import lcd, DATA, PANEL
from display_events import MESSAGE, PENDING, ROOT, address, item
from display_images import callbacks
from display_leveling import UI, menu_fixture
from display_letters import FONT, TEXT, text_fixture
from display_shapes import DRAW, CLIP
from display_storage_test import obj
from display_visible_test import CURRENT, LOCAL, DESKTOP
from display_widget_message_test import BEVEL, BORDER, PLAIN, POINT, receive
from machine import FLASH, require

BUTTON, CAPTION = FLASH+0x49edb, FLASH+0x4a7dd
KEY, DEFAULT_EFFECT = 0x2000cdb8, 0x200028ac
PAINT = {"load_image": 2, "bitmap_paint": 3, "display_clear": 0, "font_select": 1,
	"gui_frame": 4, "gui_hline": 3, "gui_vline": 3, "gui_clip": 1, "text_rect": 3,
	"draw_background": 1, "draw_foreground": 1}


def box(m, ptr):
	return unpack("<4h", m.cpu.mem_read(ptr, 8)) if ptr else None


def clip(m, ptr, *_):
	m.events.append(("clip", box(m, ptr)))


def caption(m, text, rect, align, _):
	m.events.append(("text", text, box(m, rect), align))


@contextmanager
def paints(pair):
	with menu_fixture(pair, PAINT):
		pair.mock("gui_clip", clip)
		pair.mock("text_rect", caption)
		yield


def send(pair, name, code, payload=0, h=2):
	pair.write(MESSAGE, pack("<IhhI", code, h, 0, payload))
	if name in ("window_deliver", "window_send"):
		pair.call(name, h, MESSAGE)
	else:
		pair.call(name, MESSAGE)


def window(pair, token, handler=0, flags=2):
	pair.write(ROOT, 1, 2)
	pair.write(DESKTOP, 1, 2)
	pair.write(CURRENT, 2, 2)
	item(pair, 1, (0, 0, 319, 239), handler, 2, child=2)
	return item(pair, 2, (11, 12, 88, 115), token, parent=1, flags=flags)


def states(pair):
	pair.reset()
	for old, key in product((0, 3, 0xffffffff), (0, 1, 0x7fff, 0x8000, 0x80000000, 0xffffffff)):
		pair.write(KEY, old)
		pair.call("key_store", key)
		require(pair.original.read(KEY) == (old or key))
	with callbacks(pair, {"receive": receive}) as methods:
		for flags, down, action, old, key, name in product((0, 1, 2, 3, 0x12), (False, True),
				(None, 0, 1, 2, 255), (0, 7), (0, 19, 0x8000, 65535), ("button_event", "window_deliver")):
			ptr = window(pair, BUTTON, methods["receive"], flags)
			pair.write(ptr+32, pack("<IHH", BORDER, key, 16+256*down))
			pair.write(KEY, old)
			pair.write(POINT, pack("<iiB3x", 5, 6, action or 0))
			send(pair, name, 12, POINT if action is not None else 0)
			m = pair.original
			change = 3 if action is None else 1 if action and not down else 2 if not action and down else 0
			expected = [(38, 1, 2, change)] if change and flags & 2 else []
			require(m.events == expected)
			require(bool(m.read(ptr+38, 2) & 256) == bool(action))
			signed = key | (0xffff0000 if key & 0x8000 else 0)
			require(m.read(KEY) == (old or (signed if change == 2 else 0)))
		for token, name in ((BUTTON, "button_event"), (CAPTION, "caption_event")):
			ptr = window(pair, token, methods["receive"])
			pair.write(ptr+32, pack("<IHH", BORDER, 321, 16))
			for code in (1, 3, 5, 17, 21, 22, 23, 31, 32, 34, 40, 100):
				send(pair, name, code, POINT if code == 17 else 1)


def buttons(pair):
	pair.reset()
	item(pair, 5, (0, 0, 0, 0), 0)
	with paints(pair):
		for edge, style, pressed, disabled, option, present, via_event in product((0, 1, 2), (PLAIN, BORDER, BEVEL),
				(0, 1), (0, 1), (0, 1, 255), range(4), (0, 1)):
			ptr = window(pair, BUTTON, flags=2+16*disabled)
			pair.write(UI+0x92, edge, 1)
			pair.write(ptr+32, pack("<IHH", style, 302, 16+256*pressed))
			pair.write(ptr+40, pack("<7Ih", 101, 102, 103, 201, 202, 203, FONT, -7))
			label = 5 if option else 0
			image = TEXT if present else 0
			pair.write(ptr+72, pack("<4hIB", label, 6, 7 if present & 1 else 0, 8 if present & 2 else 0, image, option))
			if via_event:
				send(pair, "button_event", 15)
			else:
				pair.call("button_paint", ptr, 2)
			e = pair.original.events
			state = 2 if disabled else pressed
			icon = 6+state if state and present & state else 6
			require(("draw_background", 101+state) in e and ("draw_foreground", 201+state) in e)
			require(("bitmap_paint", icon, 0, 0) in e)
			require((("load_image", TEXT, BUFFER) in e) == bool(image))
			require((("display_clear",) in e) == bool(option))
			size = (1 if pressed else (PLAIN, BORDER, BEVEL).index(style)) if edge == 1 else 0
			inner = (size, size, 77-size, 103-size)
			require(("clip", inner) in e and e[-1] == ("clip", None))
			shift = int(edge == 1 and pressed)
			require(("text", address(5) if label else 0, tuple(i+shift for i in inner), 0xfffffff9) in e)


def captions(pair):
	pair.reset()
	item(pair, 5, (0, 0, 0, 0), 0)
	with paints(pair):
		for transparent, label, align, name in product((0, 1), (0, 5), (0, 1, 2, 8, 0x7fff, 0xffff),
				("caption_event", "window_send", "window_deliver")):
			ptr = window(pair, CAPTION, flags=2+transparent)
			pair.write(ptr+40, pack("<H2xIH2xII", label, FONT, align, 0x00ff00, 0x00ae45))
			send(pair, name, 15)
			e = pair.original.events
			require((("display_clear",) in e) == (not transparent))
			require(any(t[0] == "text" for t in e) == bool(label))


def connected(pair):
	pair.reset()
	pair.call("desktop_init")
	pair.write(DEFAULT_EFFECT, BORDER)
	pair.write(0x20002898, FONT)
	pair.write(TEXT, b"AB\0")
	pair.write(UI+0x92, 1, 1)
	pair.write(PANEL, 0x9341, 2)
	pair.write(CLIP, pack("<4h", 0, 0, 55, 55))
	pair.write(IMAGE, pack("<4H3I", 3, 2, 6, 16, PIXELS, 0, 0))
	pair.write(PIXELS, pack("<6H", 0xfe02, 0x00ff, 0xe7f9, 0x7777, 0x3333, 0x5555))
	button = pair.call("button_create", 2, 2, 32, 18, 1, 2, 0, 937, results=1)
	pair.call("button_font", button, FONT)
	pair.call("set_label", button, TEXT)
	for i in range(3):
		pair.call("button_bitmap", button, i, IMAGE, i, 0)
	label = pair.call("caption_create", 2, 23, 32, 18, 1, 2, 2, 138, TEXT, results=1)
	pair.call("caption_background", label, 123)
	with text_fixture(pair), lcd(pair):
		for handle in (button, label):
			pair.write(CURRENT, handle, 2)
			pair.write(DRAW+64, pack("<ii", 2, 2 if handle == button else 23))
			send(pair, "window_deliver", 15, h=handle)
			e = pair.original.events
			require(any(t[:2] == ("write", DATA) for t in e))
			require([t[1] for t in e if t[0] == "glyph"] == [65, 66])
			require(not pair.original.read(LOCAL))
	for down in (1, 1, 0):
		pair.write(PENDING, pack("<iiB3x", 7, 9, down))
		pair.call("pointer_dispatch", results=1)
		require(bool(pair.original.read(obj(pair, button)+38, 2) & 256) == bool(down))
	require(pair.original.read(KEY) == 937)
	# Deletion frees only slots zero and one. The disabled slot survives.
	disabled = pair.original.read(obj(pair, button)+78, 2)
	for handle, name in ((label, "caption_event"), (button, "button_event")):
		send(pair, name, 11, h=handle)
		ptr = obj(pair, handle)
		require(pair.original.read(ptr+(40 if handle == label else 72), 2) == 0)
		if handle == button:
			require(pair.original.read(ptr+74, 4) == 0 and pair.original.read(ptr+78, 2) == disabled)
		pair.call("window_delete", handle)


def verify(pair):
	states(pair)
	buttons(pair)
	captions(pair)
	connected(pair)
