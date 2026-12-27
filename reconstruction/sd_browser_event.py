"""Check browser messages and each mapped part of forward and backward paging."""
from itertools import product
from random import Random
from struct import pack

from machine import require
from sd_browser_page import (CALLS, EXIT_KEY, NAMES, NEXT, PREVIOUS, REVERSE, ROWS, STATE, TYPES,
	check_render, continuation, prepare_names, screen, stop_at_request)
from sd_browser_start import BASE, COUNT, CURSOR, DEPTH, LEVELS, MENU, PATH, UI, WINDOW
from sd_files import FILE

MESSAGE, SELECTED = 0x20003100, BASE+0x13c
FORWARD, BACK = 0x46c02, 0x4711c
SERVICES = dict(CALLS, browser_page=0, dialog_screen=1, window_default=1)


def buttons(pair):
	for i, addr in enumerate((NEXT, PREVIOUS, EXIT_KEY, *(BASE+i*24 for i in range(5)))):
		pair.write(addr, 0x8001+i, 2)
	pair.write(WINDOW, 0x9abc, 2)


def event(pair, hits, button, request=None, code=38, action=2):
	hits.clear()
	pair.write(MESSAGE, pack("<IHHI", code, 71, 0x8001+button, action))
	pair.call("browser_event", MESSAGE)
	require(hits == ([] if request is None else [request]), "Browser request", button, hits)
	return pair.original


def messages(pair, hits):
	buttons(pair)
	for code, action in product((*range(64), 0xffffffff), (0, 1, 2, 0xffffffff)):
		m = event(pair, hits, 8, code=code, action=action)
		require(m.events == ([] if code in (12, 13, 15, 38) else [("window_default", MESSAGE)]))


def select(pair, hits, values):
	buttons(pair)
	for button, direction, flag, length, valid in product(range(5), (0, 1, 2, 255), (0, 1, 2, 255),
			(0, 1, 9, 99), (0, 1)):
		values["window_valid"] = valid
		slot = 4-button if direction == 1 else button
		pair.write(DEPTH, 8, 1)
		pair.write(REVERSE, direction, 1)
		pair.write(ROWS, 0, 1)  # Stock tests the first character, not the row count.
		prepare_names(pair, 0b01010)
		pair.write(TYPES+slot, flag, 1)
		text = (bytes([0x90+slot])+b"/test"+b"Q"*100)[:length]
		pair.write(NAMES+200*slot, text+b"\0")
		pair.write(PATH, b"\x7e"*100)
		pair.write(SELECTED, b"\x9c"*151)
		m = event(pair, hits, button+3)
		if not length:
			require(not m.events)
			continue
		require(m.events.count(("window_delete", 0xffff9abc)) == valid)
		require(m.read(DEPTH, 1) == 8+(flag == 1))
		if flag == 1:
			require(m.events[-1] == ("browser_page",))
			require(m.cpu.mem_read(PATH, 100) == text.ljust(100, b"\0"))
			require(m.cpu.mem_read(SELECTED, 151) == b"\x9c"*151)
		else:
			require(m.events[-1] == ("dialog_screen", 1))
			require(m.cpu.mem_read(SELECTED, 151) == text.ljust(150, b"\0")+b"\x9c")
			require(m.cpu.mem_read(PATH, 100) == b"\x7e"*100)
	# If handles repeat, an empty slot does not consume the release.
	for direction in (0, 1):
		for index in range(5):
			pair.write(BASE+24*index, 0x8004, 2)
			pair.write(NAMES+200*index, b"\0")
			pair.write(TYPES+index, 0, 1)
		pair.write(REVERSE, direction, 1)
		pair.write(NAMES+200*(0 if direction else 4), b"1:/model.gco\0")
		m = event(pair, hits, 3)
		require(m.string(SELECTED) == b"1:/model.gco")


def leave(pair, hits, values):
	buttons(pair)
	for path, alternate, valid in product((b"1:", b"1:/A", b"1:/A/B/", b"missing"), (0, 1, 2, 255), (0, 1)):
		depth = path.count(b"/") + int(path == b"missing")
		values["window_valid"] = valid
		pair.write(UI+0x1d8, alternate, 1)
		pair.write(DEPTH, depth, 1)
		pair.write(LEVELS, b"\x6a"*120)
		pair.write(PATH, path+b"\0")
		pair.write(CURSOR, 311)
		pair.write(COUNT, 99)
		m = event(pair, hits, 2)
		if not depth:
			require(m.read(CURSOR) == m.read(COUNT) == 0)
			require(m.events[-1] == (("menu_back",) if alternate == 1 else ("menu_01",)))
			require(m.read(MENU+52, 1) == (12 if alternate == 1 else 2))
		elif b"/" in path:
			require(m.string(PATH) == path.rsplit(b"/", 1)[0] and m.read(DEPTH, 1) == depth-1)
			require(m.events[-1] == ("browser_page",))
			require(m.cpu.mem_read(LEVELS+12*depth, 12) == bytes(12))
		else:
			require(not m.events and m.string(PATH) == path)


def requests(pair, hits):
	buttons(pair)
	bounds = (0, 1, 3, 4, 5, 0x7fffffff, 0x80000000, 0xffffffff)
	for reverse, depth, first, available in product((0, 1), (0, 5, 9), bounds, bounds):
		pair.write(DEPTH, depth, 1)
		level = LEVELS+depth*12
		pair.write(level, first)
		pair.write(level+(8 if reverse else 4), available)
		pair.write(CURSOR, 537)
		pair.write(COUNT, 555)
		pair.write(ROWS, 3, 1)
		has_page = 1 <= available <= 0x7fffffff
		site = BACK if reverse else FORWARD
		m = event(pair, hits, reverse, site if has_page else None)
		require(m.events == [("text_encoding_default",)])
		cursor = 537
		if has_page:
			if not reverse:
				cursor = available+1
			elif 4 <= first <= 0x7fffffff:
				cursor = first-1
		require(m.read(CURSOR) == cursor)
		require(m.read(COUNT) == (0 if has_page else 555) and m.read(ROWS, 1) == (0 if has_page else 3))


def results(pair, hits, values, reverse):
	for count, status, depth, valid, cursor in product(range(7), (0, 1, 2, 255), (0, 9), (0, 1),
			(0, 1, 57, 0xffffffff)):
		level = LEVELS+12*depth
		values.update(window_valid=valid, window_create=0x18765, first=0xfffe if valid else 500)
		pair.write(DEPTH, depth, 1)
		pair.write(WINDOW, 0x9abc, 2)
		pair.write(UI+0x1ed, valid, 1)
		page = 0 if reverse else 0xffffffff
		pair.write(level, pack("<III", 7, 42, page))
		pair.write(CURSOR, cursor)
		pair.write(ROWS, count, 1)
		pair.write(STATE, status, 1)
		prepare_names(pair, 0b10101 if valid else 0b01010)
		hits.clear()
		pair.call("browser_event", MESSAGE)
		m = pair.original
		next_cursor = max(cursor-1, 0) if reverse else (cursor+1) & 0xffffffff
		require(m.read(CURSOR) == next_cursor)
		first, last = 7, 42
		if count == status == 1:
			if reverse:
				last = cursor
			else:
				first = cursor
		if count >= 5:
			if reverse:
				first = cursor
			else:
				last = cursor
		if not reverse and status == 2:
			last = 0
		require(m.read(level) == first and m.read(level+4) == last)
		render = count >= 5 or (count and status == 2)
		if render:
			page = (page + (-1 if reverse else 1)) & 0xffffffff
		require(m.read(level+8) == page)
		if render:
			require(not hits)
			check_render(m, min(count, 5), reverse)
		else:
			require(not m.events and hits == ([] if status == 2 else [BACK if reverse else FORWARD]))


def verify(pair):
	pair.reset(Random(0x46b9c).randbytes(65536))
	with pair.intercept(*SERVICES), stop_at_request(pair, [FORWARD, BACK], saved=7) as hits:
		values = screen(pair, SERVICES)
		messages(pair, hits)
		select(pair, hits, values)
		leave(pair, hits, values)
		requests(pair, hits)
		for reverse, site, symbol in ((0, FORWARD, "browser_next_continue"), (1, BACK, "browser_previous_continue")):
			with continuation(pair, "browser_event", site+4, symbol, {4: FILE, 5: BASE}, saved=7) as view:
				results(view, hits, values, reverse)
