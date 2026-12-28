"""Check both halves of a progress bar, the label position, and widget lifetime."""
from itertools import product
from struct import pack

from display_bus import lcd, DATA, PANEL
from display_button_test import DEFAULT_EFFECT, box, clip, send, window
from display_events import address, item
from display_letters import FONT, TEXT, text_fixture
from display_leveling import menu_fixture
from display_shapes import DRAW, CLIP
from display_storage_test import obj
from display_visible_test import CURRENT, LOCAL
from display_widget_message_test import BEVEL, BORDER, PLAIN
from machine import FLASH, require

TOKEN = FLASH+0x4a975
LABEL = b"Bar"
SERVICES = {"gui_text_width": 1, "gui_text_height": 0, "gui_clip": 1, "draw_text": 1, "text_position": 2,
	"draw_background": 1, "draw_foreground": 1, "display_clear": 0, "widget_border": 2}


def width(m, p, *_):
	text = m.string(p)
	m.events.append(("width", text))
	return len(text)*7


def draw(m, p, *_):
	m.events.append(("draw", m.string(p)))


def border(m, obj, ptr, *_):
	m.events.append(("edge", obj, box(m, ptr)))


def tests(pair):
	pair.reset()
	item(pair, 5, (0, 0, 0, 0), 0)
	pair.write(address(5), LABEL+b"\0")
	with menu_fixture(pair, SERVICES) as result:
		result["gui_text_height"] = 13
		pair.mock("gui_text_width", width)
		pair.mock("draw_text", draw)
		pair.mock("gui_clip", clip)
		pair.mock("widget_border", border)
		for edge, label, align, (low, high), delta, dx in product(range(3), (0, 5), (0, 1, 2, 3, 0xfffe),
				((0, 100), (-10, 10), (2, 2), (10, 0)), (-2, 0, 1, 10, 33, 99, 100, 103), (-9, 0)):
			ptr = window(pair, TOKEN)
			value = low+delta
			style = (PLAIN, BORDER, BEVEL)[edge]
			pair.write(ptr+32, pack("<IhHi5IhhhHii", style, 236, 0, value, FONT,
				101, 102, 201, 202, label, dx, -4, align, low, high))
			pair.write(DRAW+42, 0x8123, 2)
			send(pair, "progress_event", 15)
			m = pair.original
			f = high-low
			clamped = min(max(value, low), high)
			split = edge+(int((clamped-low)*(78-2*edge)/f) if f else 0)
			number = int(delta*100/f) if f else 0
			text = LABEL if label else f"{number}%".encode()
			x = edge
			if align & 3 == 1:
				x = 77-7*len(text)-edge
			elif align & 3 == 2:
				x = int((78-7*len(text))/2)
			position = ("text_position", (x+dx) & 0xffffffff, 41)
			require(m.events == [("width", text), ("gui_text_height",),
				("clip", (edge, edge, split-1, 103-edge)), ("draw_background", 101), ("draw_foreground", 201),
				("display_clear",), position, ("draw", text),
				("clip", (split, edge, 77-edge, 103-edge)), ("draw_background", 102), ("draw_foreground", 202),
				("display_clear",), position, ("draw", text), ("clip", None), ("edge", ptr, (0, 0, 77, 103))])
			require(m.read(DRAW+42, 2) == 0x8123)
		for code in (1, 3, 5, 12, 21, 22, 23, 31, 32, 34, 40, 100):
			send(pair, "progress_event", code)


def connected(pair):
	pair.reset()
	pair.call("desktop_init")
	pair.write(DEFAULT_EFFECT, BEVEL)
	pair.write(PANEL, 0x9341, 2)
	pair.write(DRAW+20, 1, 1)
	pair.write(TEXT, LABEL+b"\0")
	h = pair.call("progress_create", 0, 0, 66, 22, 1, 2, 0, 312, results=1)
	pair.call("progress_font", h, FONT)
	pair.write(CURRENT, h, 2)
	ptr = obj(pair, h)
	require(pair.original.read(ptr+32) == PLAIN)
	with text_fixture(pair), lcd(pair):
		# Compare the contents of the local percentage string, not its stack pointer.
		def decode(m, p, *_):
			value = m.read(p, 1)
			m.events.append(("decode", value))
			return value

		def size(m, p, *_):
			m.events.append(("size", m.read(p, 1)))
			return 1

		for m in pair.machines:
			m.handlers.update(decode=decode, size=size)
		pair.write(DRAW+64, bytes(8))
		for label, style, value in product((0, TEXT), (PLAIN, BORDER, BEVEL), (0, 1, 35, 99, 100)):
			pair.call("widget_effect", h, style)
			pair.call("progress_text", h, label)
			pair.call("progress_value", h, value)
			pair.write(CLIP, pack("<4h", 0, 0, 65, 21))
			send(pair, "window_deliver", 15, h=h)
			e = pair.original.events
			require(any(t[:2] == ("write", DATA) for t in e))
			text = LABEL if label else f"{value}%".encode()
			require(bytes(t[1] for t in e if t[0] == "glyph") == text*2)
			require(pair.original.read(LOCAL) == 0)
		# A null pointer preserves the previous string. Deletion frees it.
		old = pair.original.read(ptr+64, 2)
		pair.call("progress_text", h, 0)
		require(old and pair.original.read(ptr+64, 2) == old)
	send(pair, "progress_event", 11, h=h)
	require(pair.original.read(ptr+64, 2) == 0)
	pair.call("window_delete", h)


def verify(pair):
	tests(pair)
	connected(pair)
