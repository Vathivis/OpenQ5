"""Trace entry into the five SD callers without providing any additional service."""
from collections import Counter
from contextlib import ExitStack
from itertools import chain

from unicorn import arm_const as arm

import atlas
from machine import FLASH, REGS, require
from sd_board_browser import BrowserBoard, BrowserPanel, MODELS, boot, folders, media, paint, send, service, systems_for
from sd_browser_start import BASE, WINDOW

DRAIN, DISPATCH, RECEIVE, EVENT, PAGE = 0x10964, 0x12acc, 0x27924, 0x46b9c, 0x47888
CALLBACK = FLASH+EVENT+1
RECEIVE_CALLS = (
	0x997c, 0x105ca, 0x10668, 0x10888, 0x10a96, 0x10acc, 0x1150c, 0x11604, 0x12660,
	0x12f40, 0x13178, 0x13348, 0x13470, 0x13c2c, 0x14670, 0x1482c, 0x14a9c,
	0x1af1c, 0x1b730, 0x1b914, 0x1ca50, 0x1d4f8, 0x1ec98, 0x1f4ac, 0x1f69c, 0x207cc,
)


def incoming(raw):
	index = atlas.analyze(raw, "F103")
	require(index["base"] == FLASH)
	funcs = {f["entry"]: set(f["blocks"]) for f in index["functions"]}
	expected = {
		DRAIN: [], DISPATCH: [(0x10644, "call"), (0x109d2, "call"), (0x14a76, "branch")],
		RECEIVE: [(site, "call") for site in RECEIVE_CALLS], EVENT: [],
		PAGE: [(0x47728, "call"), (0x47884, "next")],
	}
	for entry, sites in expected.items():
		targets = funcs[entry]
		seen = []
		for block in chain(index["blocks"], index["fragment_blocks"]):
			if block["start"] in targets:
				continue
			for kind, dest in block["edges"]:
				if dest in targets:
					require(dest == entry, entry, block["site"], dest)
					seen.append((block["site"], kind))
		require(sorted(seen) == sites, entry, seen)
	# Search only the application. Check both even and Thumb values at
	# every byte alignment. This does not exclude computed addresses.
	mapped = raw[0x8000:]
	for offset in range(DRAIN, 0x10b8e):
		require((FLASH+offset).to_bytes(4, "little") not in mapped)
	for entry in (DISPATCH, RECEIVE, EVENT, PAGE):
		for bit in (0, 1):
			pattern = (FLASH+entry+bit).to_bytes(4, "little")
			require(mapped.count(pattern) == int(entry == EVENT and bit))
	refs = [(pc, literal) for pc, literal, value in index["literals"] if value == CALLBACK]
	require(sorted(refs) == [(pc, 0x47b1c) for pc in (0x46c76, 0x47192, 0x47a0c)])
	require(int.from_bytes(raw[0x47b1c:0x47b20], "little") == CALLBACK)
	return dict(incoming=sum(map(len, expected.values())), callback_loads=len(refs))


class Routes(BrowserBoard):
	def connect(self, *args):
		super().connect(*args)
		self.route = []
		self.sources = []
		self.ids = []
		self.frames = []
		for name in ("menu_02", "browser_event", "browser_page", "drain_commands",
				"window_create", "dispatch_m", "receive_commands"):
			self.at(self.entries["q5_"+name], self.called, name)

	def called(self, u, pc, width, name):
		m = self.m
		ptr = u.reg_read(REGS[0])
		sp = u.reg_read(arm.UC_ARM_REG_SP)
		lr = u.reg_read(arm.UC_ARM_REG_LR)-1-FLASH
		if name == "window_create":
			if m.read(sp+4) != CALLBACK:
				return
			require(tuple(u.reg_read(x) for x in REGS[:4]) == (0, 30, 320, 210))
			require(m.read(sp) == 2 and not m.read(sp+8))
			if self.original:
				self.frames.append((name, lr))
		elif name == "browser_event":
			message = m.read(ptr)
			self.ids.append(message)
			# Source and data can be uninitialized on unrelated messages.
			if message != 38 or m.read(ptr+8) != 2:
				return
			require(m.read(ptr+4, 2) == m.read(WINDOW, 2) != 0)
			source = m.read(ptr+6, 2)
			buttons = [m.read(BASE+i, 2) for i in (24, 0x10c, 0xf4)]
			require(source in buttons, source, buttons)
			self.sources.append(buttons.index(source))
		elif name == "dispatch_m":
			require(m.read(ptr+6, 2) == 114 and (not self.original or lr == 0x10648))
		elif name == "receive_commands":
			require(not self.original or lr == 0x105ce)
		else:
			require(name in ("menu_02", "browser_page"))
			if self.original:
				self.frames.append((name, lr, sp))
		self.route.append(name)


def verify(sections, entries, raw=None, offsets=None):
	report = incoming(raw) if raw is not None else {}
	v = media(sections, entries)
	panel = BrowserPanel(sections, entries)
	with ExitStack() as stack:
		boards = boot(stack, systems_for(sections, entries, raw, offsets), panel, v, Routes)
		rows = folders(boards)
		paint(boards, (185, 162), service.NEXT, MODELS, 5, rows[5:10], 1)
		paint(boards, (103, 162), service.PREVIOUS, MODELS, 4, rows[:5], 0)
		send(boards, b"M114\n")
		for b in boards:
			require(b.route == boards[0].route, b.route, boards[0].route)
			require(b.ids == boards[0].ids and b.sources == [0, 1, 2])
			require(Counter(b.ids) == {1: 4, 11: 3, 12: 2, 13: 8, 15: 24, 17: 2, 33: 3, 38: 30})
			require(Counter(b.route) == dict(menu_02=1, browser_page=2, browser_event=3,
				window_create=4, dispatch_m=2, receive_commands=18))
			if b.original:
				# The menu restores its own frame, then falls straight
				# into the first page. Folder selection makes a real BL.
				first, second, window, folder, child, forward, reverse = b.frames
				require(first[0] == "menu_02" and second == ("browser_page", *first[1:]))
				require(folder[:2] == ("browser_page", 0x4772c))
				require(window == child == ("window_create", 0x47a20))
				require((forward, reverse) == (("window_create", 0x46c92), ("window_create", 0x471ae)))
			require(not b.visits["q5_drain_commands"] and b.disk.blocks == v.blocks)
			b.check()
		report.update(boots=1, callbacks=len(b.ids), releases=len(b.sources),
			scans=len(b.scans), received=b.route.count("receive_commands"), dispatched=b.route.count("dispatch_m"))
	return report
