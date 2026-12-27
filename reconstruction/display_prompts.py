"""Check dialog controls and text with synthetic labels and formatting."""
from contextlib import contextmanager
from itertools import product
from random import Random
from struct import pack

from display_images import stack
from display_leveling import MENU_SERVICES, menu_fixture, MENU, PAGE
from machine import require

DIALOG = 0x2000cd6c
FILE = 0x20002268
SERVICES = {**MENU_SERVICES, "menu_clear": 0, "caption_create": 9, "caption_background": 2,
	"caption_foreground": 2, "caption_align": 2, "caption_text": 2, "progress_create": 8,
	"progress_color": 3, "progress_value": 2, "progress_text": 2, "caption_font": 2,
	"button_align": 2, "format": 5}
del SERVICES["dialog_screen"]


@contextmanager
def prompts(pair, services=SERVICES):
	def format_info(m, out, fmt, total, count):
		value, = stack(m, 1)
		m.events.append(("format", fmt, total, count, value))
		m.write(out, f"sample {value}".encode()+b"\0")
		return 0

	def caption(m, handle, label, *_):
		text = m.string(label) if 0x2000f000 <= label < 0x20010000 else label
		m.events.append(("caption_text", handle, text))

	with menu_fixture(pair, services) as results:
		pair.mock("format", format_info)
		pair.mock("caption_text", caption)
		yield results


def verify(pair):
	rng = Random(0x25cc8)
	pair.reset(rng.randbytes(65536))
	for index in range(101):
		pair.write(0x2000ae38, b"".join(pack("<IB3x", i+51, i < index) for i in range(100)))
		require(pair.call("widget_id", results=1) == (index+51 if index < 100 else 0))
	for name in ("text_encoding_file", "text_encoding_default"):
		pair.call(name)
	pair.write(0x2000ae38, pack("<IB3x", 77, 0))
	with prompts(pair) as result:
		for kind, prev, failed in product((*range(22), 255), (1, 21), (False, True)):
			pair.write(MENU+0x32, 1, 1)
			pair.write(MENU+1, prev, 1)
			pair.write(FILE, b"0:/example.gcode\0")
			if failed:
				result["button_create"] = 0
			else:
				result.pop("button_create", None)
			pair.call("dialog_screen", kind)
			require(pair.original.read(PAGE, 1) == 21 and pair.original.read(DIALOG, 1) == kind)
			require(pair.original.read(MENU+0x32, 1) == 1+(prev != 21))
		result.pop("button_create", None)
		for state, divisor in product(range(5), (0, 1, 500, 8192)):
			pair.write(0x2000906c, pack("<III", state, divisor, 0x13572468))
			pair.call("dialog_screen", 5)
		for length in (3, 10, 31, 32, 33, 63, 98):
			path = b"0:/" + b"Y"*(length-3)
			pair.write(FILE, path+b"\0")
			pair.call("dialog_screen", 1)
			if length > 32:
				require(pair.original.string(0x2000c964) == path[:32]+b"\n"+path[32:])
