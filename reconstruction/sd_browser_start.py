"""Verify the file menu initialization up to the handoff at 0x47888."""
from itertools import product
from random import Random

from machine import require
from sd_files import FILE
from sd_reopen import MENU

BASE = 0x2000212c
LEVELS, DEPTH, WINDOW = BASE+120, BASE+240, BASE+242
CURSOR, COUNT, PATH = FILE+0x494, FILE+0x498, FILE+0x49c
UI, PAGE, TITLE = 0x2000a22c, 0x2000288e, 0x20004000
TITLE_CALLS = dict(text_background=1, display_clear=0, text_foreground=1, menu_title=0, draw_text_at=3)


def mock_calls(pair, services, results):
	def service(name, count):
		def record(m, *args):
			if count > 4:
				from unicorn.arm_const import UC_ARM_REG_SP
				sp = m.cpu.reg_read(UC_ARM_REG_SP)
				args += tuple(m.read(sp+i*4) for i in range(count-4))
			m.events.append((name, *args[:count]))
			result = results.get(name, 0)
			return result(m) if callable(result) else result
		return record
	for name, count in services.items():
		pair.mock(name, service(name, count))


def verify(pair):
	rng = Random(0x47800)
	services = dict(TITLE_CALLS, browser_page=0)
	pair.reset(rng.randbytes(65536))
	with pair.intercept(*services):
		results = {"menu_title": TITLE}
		mock_calls(pair, services, results)
		pair.write(TITLE, b"Files\0")
		for depth, current, title in product(range(49), (1, 2, 3, 255), (0, TITLE)):
			results["menu_title"] = title
			pair.write(MENU+50, depth, 1)
			pair.write(MENU+depth, current, 1)
			pair.write(LEVELS-1, b"\x7e"*126)
			pair.write(CURSOR-1, b"\x9c"*110)
			bg, fg = rng.getrandbits(32), rng.getrandbits(32)
			pair.write(UI+4, bg)
			pair.write(UI+8, fg)
			pair.call("menu_02")
			m = pair.original
			next_depth = depth+int(current != 2)
			require(m.read(MENU+50, 1) == next_depth and m.read(MENU+next_depth, 1) == 2)
			require(m.read(PAGE, 1) == 2)
			require(m.cpu.mem_read(LEVELS-1, 126) == b"\x7e"+bytes(121)+b"\x7e\0\0\x7e")
			require(m.cpu.mem_read(CURSOR-1, 110) == b"\x9c"+bytes(8)+b"1:"+bytes(98)+b"\x9c")
			require(m.events == [("text_background", bg), ("display_clear",), ("text_foreground", fg),
				("menu_title",), ("draw_text_at", title, 0, 0), ("browser_page",)])
