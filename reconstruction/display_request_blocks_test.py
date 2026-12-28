"""Check isolated mapped blocks in partial UI handlers. No external targets run."""
from itertools import product
from random import Random

from display_confirm import DIALOG, MENU, MIRROR
from display_dispatch_test import FLAGS
from display_leveling import menu_fixture
from machine import require
from sd_browser_page import continuation, stop_at_request
from sd_files import FILE


def start(pair):
	registers = {4: DIALOG, 5: FILE}
	with continuation(pair, "dialog_event", 0x25a44, "display_start_ready", registers, saved=4, frame=32) as view:
		with stop_at_request(pair, (0x25a50,), saved=4, frame=32) as hits:
			for value, initial in product((0, 1, 2, 0x80000000, 0xffffffff), (0, 1, 255)):
				pair.write(DIALOG+1, initial, 1)
				before = len(hits)
				view.call("dialog_event", value)
				require(len(hits) == before+bool(value))
				require(pair.original.read(DIALOG+1, 1) == (0 if value else initial))
	with continuation(pair, "dialog_event", 0x25a54, "display_start_done", registers, saved=4, frame=32) as view:
		view.call("dialog_event")


def resume(pair):
	def position(m, file, *_):
		m.events.append(("resume_position", file))
		m.write(file+0x460, offset)

	calls = {"resume_position": 1, "resume_print": 1, "file_seek": 2, "menu_06": 0, "dialog_screen": 1}
	with menu_fixture(pair, calls) as replies, continuation(pair, "dialog_event", 0x25a6c,
			"display_resume_ready", {4: DIALOG, 5: FILE}, saved=4, frame=32) as view:
		pair.mock("resume_position", position)
		for value, marker, offset, seek, status in product((0, 1, 0xffffffff), (0, 0xa8, 0xa9),
				(0, 0x10203, 0xffffffff), (0, 1, 17), (0, 1, 0x7fffffff, 0x80000000, 0xffffffff)):
			replies.update(file_seek=seek, resume_print=status)
			pair.write(MIRROR+0x44c, marker, 1)
			pair.write(0x20009a24, 9, 1)
			pair.write(FILE+0x460, 42)
			pair.write(MENU, b"\x7f"*52)
			view.call("dialog_event", value)
			m = pair.original
			events = []
			ready = value and not (marker == 0xa8 and status >> 31)
			if not value:
				events.append(("dialog_screen", 2))
			else:
				events.extend((("resume_position", FILE), ("file_seek", FILE, offset)))
				if marker == 0xa8:
					events.append(("resume_print", FILE))
				if ready:
					events.append(("menu_06",))
			require(m.events == events, events, m.events)
			require(m.read(0x20009a24, 1) == (4 if ready else 9))
			require(m.read(MENU, 51) == (3 if ready else 1) and m.read(MENU+51, 1) == 127)


def deadlines(pair):
	with menu_fixture(pair, {"millis": 0}) as replies:
		for address in (0x4fc86, 0x4fc92):
			with continuation(pair, "ui_action", address, "display_action_time", {}, saved=8, frame=56) as view:
				for now in (0, 1, 0xffff8acf, 0xffff8ad0, 0xffffffff):
					replies["millis"] = now
					pair.write(FLAGS+4, 33)
					view.call("ui_action")
					require(pair.original.events == [("millis",)])
					require(pair.original.read(FLAGS+4) == (now+30000) & 0xffffffff)


def verify(pair):
	pair.reset(Random(0x25a44).randbytes(65536))
	start(pair)
	resume(pair)
	deadlines(pair)
