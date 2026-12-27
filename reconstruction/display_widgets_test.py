"""Check widget creation, state changes, redraws and progress text geometry."""
from itertools import product
from random import Random
from struct import pack

from display_dirty_test import DESKTOP, PENDING
from display_events import ROOT
from display_images import callbacks, stack
from display_letters import FONT, TEXT, CURSOR, text_fixture
from display_shapes import DRAW
from display_storage_test import MEMORY
from machine import require

OBJECT, EFFECT = MEMORY+4, 0x20003300


def fixture(pair):
	pair.reset()
	require(pair.call("gui_calloc", 88, results=1) == 1)
	pair.write(ROOT, 1, 2)
	pair.write(DESKTOP, 1, 2)
	pair.write(OBJECT, pack("<4h", 13, 28, 135, 47))
	pair.write(OBJECT+28, 2, 2)
	pair.write(TEXT, b"example\0\0")


def creation(pair):
	def effect(m, msg, *_):
		m.events.append(("effect", m.read(msg), m.read(msg+4, 2), m.read(msg+6, 2), m.read(msg+8)))

	def create(m, *r):
		m.events.append(("new", *r, *stack(m, 4)))
		return handle

	fixture(pair)
	rng = Random(0x49f9c)
	pair.write(0x200027c8, rng.randbytes(32))
	pair.write(0x20002898, rng.randbytes(24))
	with callbacks(pair, {"effect_event": effect}) as cb, pair.intercept("window_new"):
		pair.write(OBJECT+16, cb["effect_event"])
		pair.mock("window_new", create)
		for handle, parent, flags in product((0, 1), (-1, 0, 4, 0x1ffff), (0, 2, 0xffffffff)):
			args = (-3, 5, 120, 35, parent, flags, 0x1234, 0x8123)
			for name in ("progress_create", "button_create", "caption_create"):
				arg = args + ((TEXT,) if name == "caption_create" else ())
				require(pair.call(name, *arg, results=1) == handle)
			pair.call("widget_effect", handle, EFFECT)
			require(bool(pair.original.events) == bool(handle))
		handle = 1
		pair.call("caption_create", *args, 0, results=1)
		pair.call("caption_create", *args, TEXT+7, results=1)
		remaining = pair.original.read(0x200068c6, 2)-4
		require(pair.call("gui_allocate", remaining, results=1))
		pair.call("caption_create", *args, TEXT, results=1)
		require(pair.original.read(OBJECT+40, 2) == 0)


def setters(pair):
	fixture(pair)
	for h, v in product((0, 1), (0, 1, 0xffff, 0xffffff, 0x1000000, 0xffffffff)):
		for name in ("button_font", "button_align", "caption_font", "caption_align", "caption_background",
				"caption_foreground", "progress_font"):
			pair.call(name, h, v)
		for state in (0, 1, 2, 3, 4, 0xffffffff):
			for name in ("button_background", "button_foreground", "progress_color", "progress_text_color"):
				pair.call(name, h, state, v)
		pair.call("button_image", h, TEXT, v)
	for name in ("set_label", "caption_text"):
		fixture(pair)
		for h, s in product((0, 1), (TEXT, TEXT, TEXT+3, TEXT+7, 0)):
			pair.call(name, h, s)
	fixture(pair)
	for h, state in product((0, 1), (0, 1, 2, 3, 4, 0xffffffff)):
		pair.call("button_bitmap", h, state, TEXT, 3, -9)
		pair.call("button_bitmap", h, state, FONT, -3, 9)
		pair.call("button_set_bitmap", h, state, 0)
	fixture(pair)
	require(pair.call("gui_allocate", 6140-88, results=1) == 2)
	pair.call("button_bitmap", 1, 0, TEXT, 0, 0)
	require(pair.original.read(OBJECT+74, 2) == 0)


def metrics(pair):
	fixture(pair)
	with text_fixture(pair):
		for scale in (0, 1, 2, 127, 128, 255):
			pair.write(FONT+23, scale, 1)
			pair.call("font_height", results=1)
			pair.call("gui_text_height", results=1)
			for text in (0, TEXT, TEXT+2, TEXT+7):
				pair.call("gui_text_width", text, results=1)
	values = (-2147483648, -1000000000, -1234, -10, -1, 0, 1, 9, 10, 99, 100, 999999999, 2147483647)
	for value in values:
		pair.write(CURSOR, TEXT)
		pair.call("gui_digits", value, results=1)
		pair.call("gui_integer", value, CURSOR)
		require(pair.original.read(CURSOR) == TEXT+len(pair.original.string(TEXT)))
		for sep, digits, fraction in product((44, 46), (1, 2, 4, 9), (0, 1, 2)):
			pair.write(DRAW+0x48, sep, 1)
			pair.write(CURSOR, TEXT)
			width = digits + (value < 0) + (fraction != 0)
			pair.call("gui_decimal", value, width, fraction, CURSOR)


def progress(pair):
	def width(m, p, count, *_):
		s = m.string(p)
		m.events.append(("width", s, count))
		return len(s)*7

	def dirty(m, h, r, *_):
		m.events.append(("dirty", h, bytes(m.cpu.mem_read(r, 8))))

	fixture(pair)
	pair.write(OBJECT+32, EFFECT)
	pair.write(OBJECT+44, FONT)
	pair.write(FONT+20, bytes((11, 12, 1, 1)))
	pair.write(DRAW+24, FONT+0x80)
	with pair.intercept("line_width", "window_invalidate_rect"):
		pair.mock("line_width", width)
		pair.mock("window_invalidate_rect", dirty)
		pair.call("progress_value", 0, 35)
		pair.call("progress_text", 0, TEXT)
		for align, dx, inset, (low, high) in product(range(4), (-3, 0, 24), (0, 3), ((0, 100), (-10, 7), (0, 0))):
			pair.write(EFFECT+20, inset)
			pair.write(OBJECT+66, pack("<hhhii", dx, 1, align, low, high))
			pair.write(OBJECT+40, low & 0xffffffff)
			pair.write(OBJECT+64, 0, 2)
			for value in (low-1, low, 1, 5, 20, high, high+1, 1):
				pair.call("progress_value", 1, value)
				require(pair.original.read(DRAW+24) == FONT+0x80)
			for p in (TEXT, TEXT, TEXT+1, 0, TEXT+7):
				pair.call("progress_text", 1, p)
				pair.call("progress_value", 1, high)
				require(pair.original.read(DRAW+24) == FONT+0x80)
	# Stack addresses differ. Compare the characters read by each encoding callback.
	def decode(m, p, *_):
		code = m.read(p, 1)
		m.events.append(("decode", code))
		return code

	def size(m, p, *_):
		m.events.append(("size", m.read(p, 1)))
		return 1

	with text_fixture(pair):
		for m in pair.machines:
			m.handlers.update(decode=decode, size=size)
		pair.write(OBJECT+64, bytes(16))
		pair.write(OBJECT+76, 100)
		pair.write(OBJECT+40, 0)
		pair.write(PENDING, 0, 2)
		pair.write(OBJECT+28, 2, 2)
		pair.call("progress_value", 1, 70)
		require(pair.original.read(PENDING, 2) == 1)
		require(bytes(e[1] for e in pair.original.events if e[0] == "decode") == b"0%70%")


def verify(pair):
	creation(pair)
	setters(pair)
	metrics(pair)
	progress(pair)
