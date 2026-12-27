"""Compare the mapped browser entry and its isolated application continuation."""
from contextlib import contextmanager
from copy import copy
from itertools import product
from random import Random

from elftools.elf.elffile import ELFFile
import unicorn as uc
from unicorn import arm_const as arm

import build
from machine import EXIT, FLASH, REGS, SP, require
from sd_browser_start import BASE, COUNT, CURSOR, DEPTH, LEVELS, MENU, PATH, TITLE, TITLE_CALLS, UI, WINDOW, mock_calls
from sd_files import FILE

NAMES, TYPES, ROWS, STATE = FILE+0x500, FILE+0x8e8, FILE+0x8ed, FILE+0x8ee
LABELS, REVERSE = 0x2000ad54, BASE+0xf1
PREVIOUS, NEXT, EXIT_KEY = BASE+0xf4, BASE+0x10c, BASE+0x124
CALLS = dict(TITLE_CALLS, text_encoding_default=0, text_encoding_file=0, clear_area=4,
	window_valid=1, window_delete=1, window_create=7, button_create=8, set_label=2, button_image=3,
	button_bitmap=5, button_font=2, button_default_background=2, button_default_foreground=2, gui_pump=0,
	ui_set_code=1, menu_back=0, menu_01=0, font_select=1, display_file_name=4, tick_count=0)


@contextmanager
def stop_at_request(pair, sites, saved=8, frame=152):
	"""End the original comparison at the application BL. Never run the target."""
	m = pair.original
	hits = []

	def stop(cpu, pc, size, data):
		require(size == 4 and cpu.reg_read(REGS[0]) == FILE, "Request argument")
		require(cpu.reg_read(arm.UC_ARM_REG_SP) == SP-frame, "Request frame")
		hits.append(pc-FLASH)
		# Unwind the stock frame for the comparator, without resuming the page.
		for i in range(saved):
			cpu.reg_write(REGS[4+i], m.read(SP-4*(saved+1-i)))
		require(m.read(SP-4) == EXIT | 1)
		cpu.reg_write(arm.UC_ARM_REG_SP, SP)
		cpu.reg_write(arm.UC_ARM_REG_PC, EXIT | 1)

	hooks = []
	try:
		for site in sites:
			hooks.append(m.cpu.hook_add(uc.UC_HOOK_CODE, stop, None, FLASH+site, FLASH+site))
		yield hits
	finally:
		for hook in hooks:
			m.cpu.hook_del(hook)


@contextmanager
def continuation(pair, name, offset, local, registers, saved=8, frame=152):
	"""Run one private block with independent inputs. Keep its original owner."""
	def start(cpu, pc, size, data):
		require(cpu.reg_read(arm.UC_ARM_REG_SP) == SP, "New continuation fixture")
		for i in range(saved):
			pair.original.write(SP-4*(saved+1-i), cpu.reg_read(REGS[4+i]))
		pair.original.write(SP-4, cpu.reg_read(arm.UC_ARM_REG_LR))
		cpu.reg_write(arm.UC_ARM_REG_SP, SP-frame)
		for index, value in registers.items():
			cpu.reg_write(REGS[index], value)

	with (build.OUT/"compare.elf").open("rb") as stream:
		symbol, = ELFFile(stream).get_section_by_name(".symtab").get_symbol_by_name(local)
		require(symbol["st_info"]["bind"] == "STB_LOCAL")
		address = symbol["st_value"] & ~1
	view = copy(pair)
	key = "q5_"+name
	view.entries = {**pair.entries, key: address}
	view.offsets = {**pair.offsets, key: offset}
	hook = pair.original.cpu.hook_add(uc.UC_HOOK_CODE, start, None, FLASH+offset, FLASH+offset)
	try:
		yield view
	finally:
		pair.original.cpu.hook_del(hook)


def screen(pair, services=CALLS):
	# A stack buffer address depends on compiler layout. Compare its contents.
	def format_name(m, path, width, split, out):
		require(SP-512 <= out <= SP-100 and m.cpu.mem_read(out, 100) == bytes(100))
		name = m.string(path)
		m.events.append(("display_file_name", path, width, split, name))
		m.write(out, b"["+name[:32]+b"]\0")

	def label(m, handle, value, *_):
		m.events.append(("set_label", handle, m.string(value) if value >= SP-512 else value))

	def time(m):
		i = sum(e[0] == "tick_count" for e in m.events)-1
		return (values["initial_tick"] + (0, 0, 2999, 3000, 3001, 9000)[i]) & 0xffffffff

	def button(m):
		return (values["first"]+sum(e[0] == "button_create" for e in m.events)-1) & 0xffffffff

	values = dict(tick_count=time, initial_tick=7, first=100, window_valid=1, menu_title=TITLE,
		window_create=345, button_create=button)
	mock_calls(pair, services, values)
	pair.mock("display_file_name", format_name)
	pair.mock("set_label", label)
	for i, addr in enumerate((LABELS+4, LABELS+8, 0x2000aaac, LABELS+16, LABELS+20, LABELS+24)):
		pair.write(addr, TITLE+32*(i+1))
	return values


def prepare_names(pair, pattern):
	for i in range(5):
		pair.write(NAMES+200*i, bytes([65+i])+b"-test.gco\0")
		pair.write(TYPES+i, (pattern >> i) & 1, 1)


def check_render(m, count, reverse):
	require(m.read(REVERSE, 1) == reverse)
	require(sum(e[0] == "button_create" for e in m.events) == 3+count)
	slots = [4-i if reverse else i for i in range(count)]
	require([e[1] for e in m.events if e[0] == "display_file_name"] == [NAMES+200*i for i in slots])
	require([e[2] for e in m.events if e[0] == "set_label" and isinstance(e[2], bytes)] ==
		[b"["+m.string(NAMES+200*i)+b"]" for i in slots])
	require(m.events[-3:] == [("gui_pump",), ("text_encoding_default",), ("ui_set_code", 6)])


def last(pair, rng):
	for text in (b"", b"/", b"1:/A//B/C.gco", bytes(range(1, 256))*2, rng.randbytes(1024).replace(b"\0", b"a")):
		pair.write(TITLE, text+b"\0/\0")
		for ch in (*range(256), -1, 0x12f, -256, 0x80000000):
			offset = (text+b"\0").rfind(bytes([ch & 255]))
			found = pair.call("string_last", TITLE, ch, results=1)
			require(found == (0 if offset == -1 else TITLE+offset))


def entry(pair, hits, rng):
	for depth, cursor in product(range(10), (0, 1, 0x7fffffff, 0x80000000, 0xffffffff)):
		pair.write(DEPTH, depth, 1)
		pair.write(LEVELS+12*depth, cursor)
		pair.write(CURSOR, rng.randbytes(STATE+2-CURSOR))
		path = bytes(pair.original.cpu.mem_read(PATH, 100))
		hits.clear()
		pair.call("browser_page")
		m = pair.original
		require(hits == [0x4794c])
		require(m.read(CURSOR) == cursor and not m.read(COUNT))
		require(m.cpu.mem_read(PATH, 100) == path and m.cpu.mem_read(NAMES, 1007) == bytes(1007))
		require([e[0] for e in m.events] == ["text_encoding_default", "text_foreground", "menu_title",
			"draw_text_at", "draw_text_at", "text_encoding_file", "tick_count"])


def pages(pair, hits, values):
	for count, status, depth, labels, first in product(range(7), (0, 1, 2, 255), (0, 5, 9), (0, 1), (12, 0x18001)):
		if not count and status == 2:
			continue
		cursor = (0xffffffff - depth) & 0xffffffff
		values.update(first=first, window_create=first+30)
		pair.write(UI+0x1ed, labels, 1)
		pair.write(DEPTH, depth, 1)
		pair.write(LEVELS+12*depth, bytes(12))
		pair.write(CURSOR, cursor)
		pair.write(ROWS, count, 1)
		pair.write(STATE, status, 1)
		prepare_names(pair, 0b01010 if labels else 0b10101)
		hits.clear()
		pair.call("browser_page")
		m = pair.original
		require(m.read(CURSOR) == (cursor+1) & 0xffffffff)
		require(m.read(LEVELS+12*depth) == (cursor if status == count == 1 else 0))
		require(m.read(LEVELS+12*depth+4) == (cursor if count >= 5 else 0))
		require(m.events.count(("write", 0x40003000, 4, 0xaaaa)) == int(count < 5))
		if count < 5 and status != 2:
			require(hits == [0x4794c] and len(m.events) == 1)
		else:
			require(not hits)
			check_render(m, min(count, 5), 0)


def empty(pair, hits, values):
	for path, language, alternate, valid, wrap in product((b"1:", b"1:/A", b"1:/A/B", b"bad"),
			(0, 6, 7, 10, 12, 255), (0, 1, 2), (0, 1), (False, True)):
		depth = path.count(b"/") + int(path == b"bad")
		values.update(window_valid=valid, initial_tick=0xffffff00 if wrap else 100)
		pair.write(DEPTH, depth, 1)
		pair.write(LEVELS, b"\x7e"*120)
		pair.write(WINDOW, 0xf009, 2)
		pair.write(PATH, path+b"\0")
		pair.write(UI+0x84, language, 1)
		pair.write(UI+0x1d8, alternate, 1)
		pair.write(ROWS, 0, 1)
		pair.write(STATE, 2, 1)
		hits.clear()
		pair.call("browser_page")
		m = pair.original
		parent = b"/" in path
		require(hits == ([0x4794c] if parent else []))
		require(m.events.count(("tick_count",)) == 4+wrap+parent)
		require(m.events.count(("window_delete", 0xfffff009)) == (valid if not depth or parent else 0))
		if parent:
			require(m.read(DEPTH, 1) == depth-1 and m.string(PATH) == path.rsplit(b"/", 1)[0])
			require(m.cpu.mem_read(LEVELS+12*depth, 12) == bytes(12))
			require(m.read(CURSOR) == 0x7e7e7e7e)
		elif not depth:
			require(m.events[-1] == (("menu_back",) if alternate == 1 else ("menu_01",)))
			require(m.read(MENU+52, 1) == (12 if alternate == 1 else 2))
		else:
			require(m.string(PATH) == path and m.read(DEPTH, 1) == depth)


def verify(pair):
	rng = Random(0x47888)
	pair.reset(rng.randbytes(65536))
	last(pair, rng)
	with pair.intercept(*CALLS), stop_at_request(pair, [0x4794c]) as hits:
		values = screen(pair)
		entry(pair, hits, rng)
		registers = {4: FILE, 5: LABELS, 6: BASE, 7: UI, 9: FLASH+0x6d53c, 10: FLASH+0x691b4}
		with continuation(pair, "browser_page", 0x47950, "browser_page_continue", registers) as view:
			pages(view, hits, values)
			empty(view, hits, values)
