"""Check font callbacks, byte counts, visible passes, coordinates and line alignment."""
from contextlib import contextmanager
from itertools import product
from random import Random
from struct import pack

from display_images import callbacks, TARGET
from display_shapes import DRAW
from machine import require

FONT, ENCODING, OPS = 0x20003000, 0x20003100, 0x20003200
TEXT, RECT, OTHER, CURSOR = 0x20003600, 0x20003800, 0x20003810, 0x20003820
X, Y, ALIGN = DRAW+0x22, DRAW+0x24, DRAW+0x2c
ORIGIN, CLIP_PTR, OBSERVER = DRAW+0x20, DRAW+0x10, 0x2000ce48


def encode_length(m, address):
	return 2 if m.read(address, 1) & 128 else 1


def decode(m, address, *_):
	m.events.append(("decode", address))
	return m.read(address, encode_length(m, address))


def size(m, address, *_):
	m.events.append(("size", address))
	return encode_length(m, address)


def advance(code):
	return 1 + code % 9


def width(m, code, *_):
	m.events.append(("width", code))
	return advance(code)


def glyph(m, code, *_):
	x, y = m.read(X, 2), m.read(Y, 2)
	m.events.append(("glyph", code, x, y))
	m.write(X, (x + advance(code)) & 65535, 2)


def observe(m, code, *_):
	m.events.append(("observe", code, m.read(X, 2)))


def length(m, text, limit, *_):
	m.events.append(("length", text, limit))
	return min(limit, len(m.string(text).split(b"\n")[0]))


def line_width(m, text, count, *_):
	m.events.append(("line width", text, count))
	return 3*count


def draw(m, text, count, *_):
	m.events.append(("line", text, count, m.read(X, 2), m.read(Y, 2)))
	m.write(X, (m.read(X, 2) + 3*count) & 65535, 2)


@contextmanager
def text_fixture(pair):
	remaining = {}
	passes = [1]

	def first(m, area, *_):
		m.events.append(("first", m.read(area, 8) if area else None))
		remaining[m] = passes[0]
		return int(passes[0] > 0)

	def following(m, *_):
		m.events.append(("next",))
		remaining[m] -= 1
		return int(remaining[m] > 0)

	ops = (decode, size, width, glyph, observe, length, line_width, draw)
	with pair.intercept("visible_first", "visible_next"), callbacks(pair, {f.__name__: f for f in ops}) as cb:
		pair.mock("visible_first", first)
		pair.mock("visible_next", following)
		pair.write(FONT, pack("<5I4B", cb["glyph"], cb["width"], 0, 0, 0, 11, 12, 1, 1))
		pair.write(OPS, pack("<III", cb["line_width"], cb["length"], cb["draw"]))
		pair.write(ENCODING, pack("<II", cb["decode"], cb["size"]))
		pair.write(DRAW+0x18, pack("<II", FONT, ENCODING))
		pair.write(ORIGIN, 13, 2)
		pair.write(DRAW+0x40, pack("<ii", -3, 5))
		pair.write(CLIP_PTR, 0)
		pair.write(TARGET, 0)
		pair.write(OBSERVER, cb["observe"])
		yield cb, passes


def verify(pair):
	rng = Random(0x5ecc4)
	pair.reset(rng.randbytes(65536))
	for _ in range(120):
		a, b = [sorted(rng.sample(range(-10, 11), 4)) for i in range(2)]
		pair.write(RECT, pack("<4h", *a))
		pair.write(OTHER, pack("<4h", *b))
		pair.call("rect_overlaps", RECT, OTHER, results=1)
	pair.write(RECT, pack("<4h", 13, 15, 23, 24))
	with text_fixture(pair) as (cb, passes):
		for scale, align in product((0, 1, 2, 255), range(16)):
			pair.write(FONT+23, scale, 1)
			pair.write(ALIGN, align, 2)
			pair.call("text_baseline", results=1)
			pair.call("text_spacing", results=1)
			pair.call("text_position", 65537, -2, results=1)
			pair.call("text_character", 10)
			pair.call("text_background", rng.getrandbits(32))
			pair.call("text_foreground", rng.getrandbits(32))
		pair.write(FONT+23, 1, 1)
		for hook, code in product((0, cb["observe"]), (0, 10, 13, 32, 90, 0x1234, 65535)):
			pair.write(OBSERVER, hook)
			pair.call("text_character", code)
			pair.call("character_width", code, results=1)
		pair.write(TEXT, b"A\x81\x34Z\n\0")
		pair.write(CURSOR, TEXT)
		for code in (65, 0x3481, 90, 10, 0):
			require(pair.call("next_character", CURSOR, results=1) == code)
		for count in range(6):
			pair.call("text_bytes", TEXT, count, results=1)
		for ptr, count, ops in product((0, TEXT), (0, 1, 2, 3, 4), (0, OPS)):
			pair.write(FONT+16, ops)
			pair.call("line_length", ptr, count, results=1)
			pair.call("line_width", ptr, count, results=1)
		for target, clip, ops, n in product((0, 1), (0, OTHER, RECT), (0, OPS), (0, 1, 3)):
			if target and clip:
				continue
			passes[0] = n
			pair.write(TARGET, target)
			pair.write(OTHER, pack("<4h", -30, -30, 0, 0))
			pair.write(CLIP_PTR, clip)
			pair.write(FONT+16, ops)
			pair.call("draw_line_text", TEXT, 3, RECT)
		pair.write(TARGET, 0)
		pair.write(CLIP_PTR, 0)
		passes[0] = 2
		for align, ops in product(range(16), (0, OPS)):
			pair.write(FONT+16, ops)
			for message in (None, b"", b"A", b"A\nB\n", b"\n\nX", b"ABCDE\r\nQ", b"\x81\x34a\nZ" if not ops else b"xyz"):
				address = 0 if message is None else TEXT
				pair.write(TEXT, (message or b"")+b"\0")
				pair.write(ALIGN, 0xa500 | align, 2)
				pair.call("draw_text_at", address, 3, 0xfffc)
				pair.write(ALIGN, align, 2)
				pair.call("draw_text", address)
