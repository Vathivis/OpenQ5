"""Check five-point touch calibration, rejections, retries and the four persistent values."""
from itertools import product
from random import Random
from struct import pack, unpack

from display_assets_test import regions
from display_bus import lcd, DATA, PANEL
from display_leveling import UI, menu_fixture
from display_samples import CURRENT, TICKS, LAST, DR, feed_samples
from display_shapes import DRAW, INK, CLIP
from machine import FLASH, require

CAL = 0x20002798
MIRROR = 0x20009a28 + 0x7ef
SERVICES = {"periodic_service": 0, "nv_write": 3, "text_background": 1, "text_foreground": 1,
	"font_select": 1, "text_encoding_file": 0, "text_encoding_default": 0, "draw_text_at": 3,
	"display_clear": 0, "menu_back": 0}
TARGETS = {"gui_hline": 3, "gui_vline": 3, "gui_point": 2, "gui_circle": 3}
NORMAL = ((300, 400), (3200, 400), (300, 2500), (3200, 2500), (1750, 1450))
EXTREMES = ((51, 51), (4059, 51), (51, 4059), (4059, 4059), (2055, 2055))


def store(m, offset, source, count, _):
	m.events.append(("save", offset, count, m.read(source, count), m.read(MIRROR, 8)))


def writes(pair):
	pair.reset()
	rng = Random(0x3fb94)
	with menu_fixture(pair, {"nv_write": 3}):
		pair.mock("nv_write", store)
		for _ in range(256):
			values = [rng.getrandbits(32) for i in range(4)]
			mirror = bytearray(rng.randbytes(8))
			pair.write(MIRROR, bytes(mirror))
			pair.call("touch_save", *values)
			expected = []
			for i, value in enumerate(values):
				expected.append(("save", 0x7ef+2*i, 2, value & 65535, int.from_bytes(mirror, "little")))
				mirror[2*i:2*i+2] = pack("<H", value & 65535)
			require(pair.original.events == expected)
			require(pair.original.cpu.mem_read(MIRROR, 8) == mirror)


def limits(points):
	def div(a, b):
		return a//b if a >= 0 else -((-a)//b)

	x, y = points[0]
	dx, dy = points[1][0]-x, points[2][1]-y
	return x-div(15*dx, 290), x+div(305*dx, 290), y-div(15*dy, 210), y+div(225*dy, 210)


def trial(pair, lang, samples, expected=None, spi=False):
	# A touch status transition drives each service call. The ADC axes are swapped.
	timeline = []
	for n, (x, y) in enumerate(samples):
		timeline.extend([(0, 0, 0)]*(n%3))
		timeline.append((1, y, x))
		timeline.extend([(0, y, x)]*(n%2))
		timeline.append((2, y, x))
	ticks = {m: iter(timeline) for m in pair.machines}

	def service(m, *_):
		state, x, y = next(ticks[m])
		m.events.append(("poll", state, x, y))
		m.write(CURRENT, pack("<HHB", 0 if spi else x, 0 if spi else y, state))
		if spi and state == 1:
			m.write(LAST, pack("<HHI", x, y, 100))

	pair.mock("periodic_service", service)
	pair.mock("nv_write", store)
	pair.write(TICKS, 125 if spi else 0)
	pair.write(LAST+4, 0)
	pair.write(UI+0x84, lang, 1)
	if spi:
		feed_samples(pair, [y for x, y in samples for i in range(4)], [x for x, y in samples for i in range(4)])
	pair.call("touch_setup_screen", limit=600000)
	e = pair.original.events
	require(e[-1] == ("menu_back",))
	require(("text_encoding_file",) in e if lang in (1, 2) else ("text_encoding_file",) not in e)
	shown = [t for t in e if t[0] == "draw_text_at"]
	token = 0x5995c if lang == 3 else 0x59974 if lang == 2 else 0x59984
	require(shown[:-1] == [("draw_text_at", FLASH+token, 80 if lang == 3 else 100, 85)]*(len(shown)-1))
	require(shown[-1] == ("draw_text_at", FLASH+(0x59994 if lang == 3 else 0x599ac), 60 if lang == 3 else 100, 100))
	require(len(shown) in (6, 11))
	if expected is not None:
		require(len(shown) == expected + 1)
	records = [t for t in e if t[0] == "poll" and t[1] == 1 and 51 <= t[2] < 4060 and 51 <= t[3] < 4060]
	require(len(records) == len(shown)-1)
	left, right, top, bottom = limits([(x, y) for _, _, y, x in records[-5:]])
	require(unpack("<4i", pair.original.cpu.mem_read(CAL, 16)) == (left, right, bottom, top))
	require(unpack("<4h", pair.original.cpu.mem_read(MIRROR, 8)) == (left, right, top, bottom))
	if spi:
		require(sum(t[:2] == ("write", DR) for t in e) == 24*len(samples))
		require(any(t[:2] == ("write", DATA) for t in e))
	else:
		require([t[1:] for t in e if t[0] == "gui_circle"] ==
			[(15, 15, 6), (305, 15, 6), (15, 225, 6), (305, 225, 6), (160, 120, 6)]*(len(records)//5))
	return len(records)


def sessions(pair):
	pair.reset()
	with menu_fixture(pair, {**SERVICES, **TARGETS}):
		for lang in (0, 1, 2, 3, 4, 128, 255):
			for flip_x, flip_y in product((False, True), repeat=2):
				trial(pair, lang, [(4096-x if flip_x else x, 4096-y if flip_y else y) for x, y in NORMAL], 5)
			trial(pair, lang, EXTREMES, 5)
			for invalid in (((50, 900), (800, 50), (4060, 900), (800, 4060)), ((0, 0), (65535, 65535))):
				trial(pair, lang, invalid+NORMAL, 5)
			trial(pair, lang, (NORMAL[0],)*5+NORMAL, 10)
			trial(pair, lang, NORMAL[:4]+((200, 400),)+NORMAL, 10)
		# Distort each edge, diagonal and center in turn. A valid fallback ends a retry.
		for index, axis, shift in product(range(5), (0, 1), (-2000, -900, -501, -300, -1, 1, 300, 499, 900, 2000)):
			points = [list(p) for p in NORMAL]
			points[index][axis] = max(51, min(4059, points[index][axis]+shift))
			trial(pair, 2, points+list(NORMAL))
		rng = Random(0x592d8)
		for n in range(160):
			noise = 50+10*n
			points = [tuple(max(51, min(4059, v+rng.randint(-noise, noise))) for v in p) for p in NORMAL]
			trial(pair, n%4, points+list(NORMAL))


def connected(pair):
	pair.reset()
	pair.write(PANEL, 0x9341, 2)
	pair.write(DRAW+0x14, 1, 1)
	pair.write(CLIP, pack("<4h", 0, 0, 319, 239))
	pair.write(INK, 0xffff, 2)
	with lcd(pair), menu_fixture(pair, SERVICES), regions(pair, 1):
		for points in (NORMAL, EXTREMES):
			trial(pair, 1, points, 5, spi=True)


def verify(pair):
	writes(pair)
	sessions(pair)
	connected(pair)
