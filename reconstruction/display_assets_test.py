"""Exercise synthetic image records, palettes, device transfers and every pixel of a full screen."""
from contextlib import contextmanager
from itertools import product
from random import Random
from struct import pack

from display_bus import lcd, DATA, PANEL
from display_images import callbacks, stack, TARGET
from display_shapes import DRAW, CLIP, MODE
from machine import require

OFFSET, BUFFER, RETRY = 0x2000ce64, 0x200028b8, 0x20002884
NAME, OTHER, OUT = 0x20005800, 0x20005a00, 0x20006400
IMAGE, PALETTE, COLORS = 0x20005900, 0x20005a00, 0x20006000
TABLE, METHODS, PIXELS = 0x2000b5cc, 0x20005880, 0x20006500


def compare_names(pair):
	for a, b, count, (first, second) in product(range(4), range(4), range(13),
			((0, 0), (0, 255), (128, 0), (255, 1), (65, 97))):
		common = bytes([0x81])*count
		pair.write(NAME+a, common+bytes((first, 0, 0, 0, 0)))
		pair.write(OTHER+b, common+bytes((second, 0, 0, 0, 0)))
		result = pair.call("compare_asset_name", NAME+a, OTHER+b, results=1)
		require(result == (first-second) & 0xffffffff)


def polled(pair, data):
	# A complete polled transaction has a command, three address bytes and the payload.
	pair.write(0x20002888, 0)
	rx = [v for chunk in data for v in (0, 0, 0, 0, *chunk)]
	pair.feed(0x40003808, [2, 1]*len(rx))
	pair.feed(0x4000380c, rx)


def load(pair):
	names = [b"", b"dot", b"dot.X", b"a"*51, b"\xf1\xf2", b"dot"]
	keys = b"\0".join(names)+b"\0"
	lens = (8, 0x10009, 0, 21, 256, 7)
	lengths = pack("<6I", *lens)

	def read(m, dest, address, count, _):
		m.events.append(("spi", address, count, dest if dest < 0x2000f000 else "local", m.read(RETRY, 1)))
		if address == 0x8000:
			m.write(dest, n, 1)
		elif 0x3000 <= address < 0x7000:
			m.write(dest, keys[address-0x3000], 1)
		elif 0x7000 <= address < 0x8000:
			m.write(dest, lengths[address-0x7000:address-0x7000+count])
		else:
			index = (address-0x2f000) >> 14
			m.write(dest, bytes([index+10])*count)

	with pair.intercept("spi_read"):
		pair.mock("spi_read", read)
		for n, request, retry in product((0, 1, 3, 5, 6, 255), (*names, b"none", b"DOt", b"do"), (0, 1, 255)):
			pair.write(NAME, request+b"\0")
			pair.write(OUT, bytes([0x39])*272)
			pair.write(RETRY, retry, 1)
			pair.call("load_image", NAME, OUT)
			events = pair.original.events
			matched = n != 255 and request in names[:n]
			require(sum(e[1] >= 0x2f000 for e in events) == matched*(1+bool(retry)))
			require(pair.original.read(RETRY, 1) == (0 if matched else retry))
			if matched:
				i = names.index(request)
				require(events[-1][1:3] == (0x2f000+i*0x4000, lens[i] & 65535))
			elif n in (0, 255):
				require(len(events) == 1)
	payload = bytes((i*71+37) & 255 for i in range(72))
	polled(pair, [b"\1", b"Q", b"5", b"\0", pack("<I", len(payload)), payload])
	pair.write(NAME, b"Q5\0")
	pair.write(RETRY, 0, 1)
	pair.call("load_image", NAME, OUT)
	require(pair.original.cpu.mem_read(OUT, len(payload)) == payload)


def screen(pair):
	def spi(m, dest, address, count, _):
		m.events.append(("screen", dest, address, count))
		m.write(dest, bytes(((address//0x3c00+i*23) & 255 for i in range(count))))

	with pair.intercept("spi_read"):
		pair.mock("spi_read", spi)
		for position, length in product((0, 17, 0x257fe, 0x257ff, 0x25800, 0xffffffff),
				(0, 1, 2, 15, 0x3c00, 0x10000, 0x10005)):
			pair.write(OFFSET, position)
			pair.call("screen_read", NAME, BUFFER, length)
			end = (position+length) & 0xffffffff
			require(pair.original.read(OFFSET) == (end if end < 0x25800 else 0))
		with lcd(pair):
			for panel in (0x9341, 0x9325):
				pair.write(PANEL, panel, 2)
				pair.write(OFFSET, 0)
				pair.call("screen_image", limit=4000000)
				events = pair.original.events
				require(pair.original.read(OFFSET) == 0)
				require([e for e in events if e[0] == "screen"] ==
					[("screen", BUFFER, 0x9000+i*0x3c00, 0x3c00) for i in range(10)])
				require(sum(e[:3] == ("write", DATA, 2) for e in events) >= 320*240)
	payload = bytes(range(37))
	polled(pair, [payload])
	pair.call("screen_read", 0x20002868, OUT, len(payload))
	require(pair.original.cpu.mem_read(OUT, len(payload)) == payload)


def palettes(pair):
	pair.write(COLORS, Random(0x59a00).randbytes(1024))
	require(not pair.call("image_palette", 0, results=1))
	for count, pointer in product((-1, 0, 1, 2, 15, 16, 255, 256, 257, 65535), (0, COLORS)):
		pair.write(PALETTE, pack("<iII", count, 0, pointer))
		pair.write(TABLE, bytes([0xe5])*516)
		result = pair.call("image_palette", PALETTE, results=1)
		require(result == (TABLE if count <= 256 and pointer else 0))
		require(pair.original.read(TABLE+512) == 0xe5e5e5e5)


@contextmanager
def regions(pair, count):
	left = {}

	def first(m, area, *_):
		m.events.append(("first", m.read(area, 8) if area else 0))
		left[m] = count
		return int(count > 0)

	def again(m, *_):
		m.events.append(("again",))
		left[m] -= 1
		return int(left[m] > 0)

	with pair.intercept("visible_first", "visible_next"):
		pair.mock("visible_first", first)
		pair.mock("visible_next", again)
		yield


def images(pair):
	def custom(m, *args):
		m.events.append(("custom", *args, *stack(m, 4), m.read(MODE, 1)))

	def bitmap(m, *args):
		m.events.append(("bitmap", *args, *stack(m, 6), m.read(MODE, 1)))

	pair.write(TARGET, 0)
	pair.write(DRAW+0x40, pack("<2i", 12, -9))
	with callbacks(pair, dict(custom=custom)) as methods, pair.intercept("draw_bitmap"):
		pair.write(METHODS, methods["custom"])
		pair.mock("draw_bitmap", bitmap)
		for count in (0, 1, 3):
			with regions(pair, count):
				for mode, depth, width, table, transparent, method in product((0, 2, 4, 7), (1, 2, 4, 8, 16),
						(5, 0xfffe), (0, PALETTE), (0, 1, 0xff), (0, METHODS)):
					pair.write(MODE, mode, 1)
					pair.write(PALETTE, pack("<III", 4, transparent, COLORS))
					pair.write(IMAGE, pack("<4H3I", width, 7, 9, depth, PIXELS, table, method))
					pair.call("gui_image", IMAGE, -15, 22)
					require(pair.original.read(MODE, 1) == mode)
					output = [e for e in pair.original.events if e[0] in ("custom", "bitmap")]
					require(len(output) == count)
					for e in output:
						require(e[-1] == (mode | 2 if table and transparent else mode & ~2))
						if not method:
							require(e[-2] == (TABLE if table else DRAW if depth == 1 else 0))
	pair.write(PANEL, 0x9341, 2)
	pair.write(MODE, 0, 1)
	pair.write(CLIP, pack("<4h", 1, 0, 8, 5))
	with lcd(pair), regions(pair, 1):
		for depth, transparent, palette in product((1, 2, 4, 8, 16), (0, 1), (0, PALETTE)):
			# With a palette, even a 16-bit pixel is an index into the 256 entries.
			data = pack("<48H", *range(48)) if depth == 16 and palette else bytes(range(96))
			pair.write(PIXELS, data)
			pair.write(PALETTE, pack("<III", 256, transparent, COLORS))
			pair.write(IMAGE, pack("<4H3I", 8, 6, depth, depth, PIXELS, palette, 0))
			pair.call("gui_image", IMAGE, -12, 9)


def verify(pair):
	pair.reset()
	compare_names(pair)
	load(pair)
	screen(pair)
	palettes(pair)
	images(pair)
