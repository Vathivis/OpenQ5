"""Check option displays, language selection, synthetic information and network text."""
from itertools import product
from random import Random
from struct import pack

from display_confirm import BUFFER, write_nv
from display_leveling import MENU, MENU_SERVICES, PAGE, UI, menu_fixture, release
from machine import require

WINDOW = {14: 0x2000cac8, 15: 0x2000ca7c, 16: 0x2000bf74, 17: 0x2000cd50,
	18: 0x2000c900, 22: 0x2000cc5c}
SERVICES = {**MENU_SERVICES, "language_labels": 0, "window_default": 1, "menu_23": 0,
	"format": 3, "nv_write": 3}
LINES = (b"Example A", b"Line two", b"ID 9876")


def draw(m, text, x, y, _):
	if text == BUFFER:
		text = bytes(m.cpu.mem_read(text, 201))
	elif 0x2000f000 <= text < 0x20010000:
		# Stock fills 100 bytes with spaces and does not specify the next byte.
		raw = bytes(m.cpu.mem_read(text, 100))
		text = raw.split(b"\0")[0]
	m.events.append(("draw", text, x, y))


def format_line(m, out, fmt, src, _):
	text = m.string(src)
	m.events.append(("format", fmt, src, text))
	m.write(out, text+b"\0")
	return len(text)


def display(pair):
	for value in (0, 1, 0x20004300, 0x7fff, 0x8000, 0xffff, 0xffffffff):
		pair.call("font_select", value, results=1)
		pair.call("caption_default_font", value)
		pair.call("ui_set_code", value)
	for key, label in product(range(256), (0, 1)):
		pair.write(UI+0x84, key, 1)
		pair.write(UI+0x1ed, label, 1)
		pair.call("language_buttons")
		require(sum(e[0] == "set_label" for e in pair.original.events) == 7*label)
		pair.write(UI+0x86, key, 1)
		pair.call("menu_18_images")
	for mode, status in product((0, 1, 2, 0xffffffff), (0, 1, 13, 14, 15, 255)):
		pair.write(0x200088d8, mode)
		pair.write(0x20009068, status, 1)
		pair.call("network_status")
		drawn = [e[1] for e in pair.original.events if e[0] == "draw"]
		require(drawn[2:9:3] == list(LINES) and drawn.count(b" "*100) == 5)


def pages(pair):
	for page in WINDOW:
		for mode, labels, old in product((0, 1, 2, 3, 6, 12, 255), (0, 1), (page, 0)):
			pair.write(MENU+0x32, 1, 1)
			pair.write(MENU+1, old, 1)
			pair.write(UI+0x1ed, labels, 1)
			pair.write(UI+0x72, bytes([mode])*2)
			pair.write(UI+0x84, bytes([mode])*3)
			if page == 17:
				pair.write(0x20002888, 0)
				pair.feed(0x40003808, [2, 1]*615)
				pair.feed(0x4000380c, b"".join(bytes(4)+s.ljust(201, b"\0") for s in LINES))
			pair.call(f"menu_{page}")
			require(pair.original.read(PAGE, 1) == page)
			require(pair.original.read(MENU+0x32, 1) == 1+(old != page))
			if page == 17:
				lines = [e[1] for e in pair.original.events if e[0] == "draw" and e[2] == 40]
				require(lines == [s.ljust(201, b"\0") for s in LINES])
				require(pair.original.read(BUFFER, 201) == 0)


def events(pair, result):
	for page, window in WINDOW.items():
		pair.write(window, 1, 2)
		for j in range(8):
			pair.write(window+4+j*24, j+2, 2)
		name = f"menu_{page}_event"
		for code, action in ((12, 0), (13, 2), (14, 2), (15, 0), (37, 2), (38, 0), (38, 1), (39, 2)):
			release(pair, name, 3, code, action)
			default = code not in ((15, 38) if page == 16 else (12, 13, 15, 38))
			require(bool(pair.original.events) == default)
		for valid, labels, h in product((0, 1), (0, 1), range(11)):
			result["window_valid"] = valid
			pair.write(UI+0x1ed, labels, 1)
			release(pair, name, h)
			if page == 16 and h in (0, *range(3, 10)):
				choice = {0: 5, 3: 1, 4: 2, 5: 3, 6: 6, 7: 7, 8: 10, 9: 12}[h]
				require(pair.original.events[:2] == [("write_nv", 0x608, 1, choice), ("language_labels",)])
				require(pair.original.read(0x2000a030, 1) == choice)


def verify(pair):
	pair.reset(Random(0x53150).randbytes(65536))
	pair.write(0x2000ae38, pack("<IB", 43, 0))
	for address, s in zip((0x20009088, 0x20008878, 0x20008898), LINES):
		pair.write(address, s+b"\0")
	with menu_fixture(pair, SERVICES) as result:
		pair.mock("draw_text_at", draw)
		pair.mock("format", format_line)
		pair.mock("nv_write", write_nv)
		display(pair)
		pages(pair)
		events(pair, result)
