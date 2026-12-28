"""Compare browser requests and the use of folder and selection buffers."""
from contextlib import contextmanager
from itertools import product
from random import Random
from struct import pack

import unicorn as uc
from unicorn import arm_const as arm

from machine import EXIT, FLASH, REGS, SP, require
from sd_blocks import DIR, LOCKS
from sd_browser_event import BACK, FORWARD, SELECTED, SERVICES, buttons, event
from sd_browser_page import NAMES, REVERSE, ROWS, STATE, TYPES, screen, stop_at_request
from sd_browser_start import BASE, COUNT, CURSOR, DEPTH, LEVELS, MENU, PATH, WINDOW
from sd_files import FILE
from sd_list import INFO, NAME, destination, readdir
from sd_media import FOLDER, PATH as JOB, Session
from sd_mkdir import mkdir
from sd_open import CFG, SAMPLE, close, read
from sd_receiver_retry import same_request
from sd_reopen import SELECTED as RETRY_PATH
from sd_resume_link import MOVE, TRAILER, write_file

PAGE_REQUEST = 0x4794c
DISPLAY = {name: count for name, count in SERVICES.items() if name != "browser_page"}


@contextmanager
def from_event(pair):
	"""End both stock frames at the page request inside the message handler."""
	m = pair.original
	hits = []

	def stop(cpu, pc, size, data):
		require(size == 4 and cpu.reg_read(REGS[0]) == cpu.reg_read(REGS[4]) == FILE)
		require(cpu.reg_read(REGS[6]) == BASE)
		require(cpu.reg_read(arm.UC_ARM_REG_SP) == SP-304)
		require(m.read(SP-156) == FLASH+0x4772d and m.read(SP-4) == EXIT | 1)
		hits.append(pc-FLASH)
		# The outer handler saves R4-R10. The page also saves R11.
		cpu.reg_write(REGS[11], m.read(SP-160))
		for i in range(7):
			cpu.reg_write(REGS[4+i], m.read(SP-32+4*i))
		cpu.reg_write(arm.UC_ARM_REG_SP, SP)
		cpu.reg_write(arm.UC_ARM_REG_PC, EXIT | 1)

	pc = FLASH+PAGE_REQUEST
	hook = m.cpu.hook_add(uc.UC_HOOK_CODE, stop, None, pc, pc)
	try:
		yield hits
	finally:
		m.cpu.hook_del(hook)
		m.cpu.ctl_flush_tb()


def page(m, path, depth, cursor):
	require(m.string(PATH) == path and m.read(DEPTH, 1) == depth)
	require(m.read(CURSOR) == cursor and not m.read(COUNT))
	require(m.cpu.mem_read(NAMES, STATE+1-NAMES) == bytes(1007))
	require([e[0] for e in m.events[-7:]] == ["text_encoding_default", "text_foreground",
		"menu_title", "draw_text_at", "draw_text_at", "text_encoding_file", "tick_count"])


def roots(pair):
	rng = Random(0x4794c)
	pair.reset(rng.randbytes(65536))
	screen(pair, DISPLAY)
	with stop_at_request(pair, (PAGE_REQUEST,)) as hits:
		for depth, current in product((0, 1, 23, 48), (1, 2, 255)):
			pair.write(MENU+50, depth, 1)
			pair.write(MENU+depth, current, 1)
			pair.write(LEVELS, rng.randbytes(124))
			pair.write(CURSOR, rng.randbytes(STATE+1-CURSOR))
			hits.clear()
			pair.call("menu_02")
			m = pair.original
			require(hits == [PAGE_REQUEST] and not m.read(WINDOW, 2))
			require(m.read(MENU+50, 1) == depth+int(current != 2))
			require(m.cpu.mem_read(LEVELS, 120) == bytes(120))
			page(m, b"1:", 0, 0)


def paging(pair):
	rng = Random(0x46c02)
	pair.reset()
	buttons(pair)
	screen(pair, DISPLAY)
	with stop_at_request(pair, (FORWARD, BACK), saved=7) as hits:
		for reverse, depth, first, last in product((0, 1), range(10), (3, 4, 0x80000000),
				(1, 0x7fffffff)):
			pair.write(DEPTH, depth, 1)
			pair.write(LEVELS+12*depth, pack("<III", first, last, last))
			pair.write(COUNT, 99)
			pair.write(CURSOR, 71)
			path = b"1:"+b"/XYZ"*depth
			pair.write(PATH, path+b"\0")
			data = rng.randbytes(1005)
			pair.write(NAMES, data+b"\x05\xa7")
			m = event(pair, hits, reverse, BACK if reverse else FORWARD)
			cursor = (first-1 if first == 4 else 71) if reverse else last+1
			require(m.read(CURSOR) == cursor and not m.read(COUNT))
			require(m.string(PATH) == path and m.cpu.mem_read(NAMES, 1005) == data)
			require(not m.read(ROWS, 1) and m.read(STATE, 1) == 0xa7)


def choose(pair, hits, slot, reverse, path, folder):
	buttons(pair)
	pair.write(REVERSE, reverse, 1)
	pair.write(TYPES+slot, int(folder), 1)
	pair.write(NAMES+200*slot, path+b"\0")
	m = event(pair, hits, 3+(4-slot if reverse else slot), PAGE_REQUEST if folder else None)
	if not folder:
		require(m.events[-1] == ("dialog_screen", 1) and m.string(SELECTED) == path)
	return m


def navigate(pair, hits):
	pair.reset()
	values = screen(pair, DISPLAY)
	for depth, slot, reverse, valid in product(range(9), range(5), (0, 1), (0, 1)):
		values["window_valid"] = valid
		parent = b"1:"+b"/Test"*depth
		child = parent+b"/folder"
		before, after = 0xffffffff-depth, 0x80000000+slot
		pair.write(DEPTH, depth, 1)
		pair.write(LEVELS+12*depth, pack("<IIIIII", before, 9, 3, after, 12, 4))
		pair.write(PATH, parent+b"\0")
		pair.write(SELECTED, b"\x7e"*150)
		m = choose(pair, hits, slot, reverse, child, True)
		page(m, child, depth+1, after)
		require(m.events.count(("window_delete", 0xffff9abc)) == valid)
		require(m.cpu.mem_read(SELECTED, 150) == b"\x7e"*150)
		event(pair, hits, 2, PAGE_REQUEST)
		page(m, parent, depth, before)
		require(m.cpu.mem_read(LEVELS+12*depth, 24) == pack("<III", before, 9, 3)+bytes(12))


def directory_path(pair):
	return pair.call("directory_open", DIR, PATH, results=1, limit=2000000)


def selected_file(pair):
	return pair.call("file_open", FILE, SELECTED, 1, results=1, limit=2000000)


def buffers(pair, hits):
	# These are independent API calls on the two buffers. No external scan
	# or dialog result is supplied. The button rows are explicit test inputs.
	for clusters, kind in product((1000, 5000, 90000), (0, 2)):
		disk = Session(pair, kind, clusters, 2, 2048)
		require(disk.call(mkdir, FOLDER) == 0)
		write_file(disk, JOB, MOVE+TRAILER, True)
		screen(pair, DISPLAY)
		pair.write(DEPTH, 0, 1)
		pair.write(LEVELS, bytes(24))
		m = choose(pair, hits, 3, 1, FOLDER, True)
		page(m, FOLDER, 1, 0)
		require(disk.call(directory_path) == 0)
		destination(pair)
		require(disk.call(readdir) == 0)
		require(m.string(NAME) == JOB.split(b"/")[-1] and m.read(INFO) == len(MOVE+TRAILER))
		for slot, reverse in product(range(5), (0, 1)):
			choose(pair, hits, slot, reverse, JOB, False)
			require(disk.call(selected_file) == 0)
			disk.call(read, MOVE+TRAILER, 64)
			disk.call(close)
		require(disk.call(readdir) == 0 and not m.read(INFO+9, 1))
		event(pair, hits, 2, PAGE_REQUEST)
		page(m, b"1:", 0, 0)
		choose(pair, hits, 0, 0, CFG, False)
		require(disk.call(selected_file) == 0)
		disk.call(read, SAMPLE, 64)
		disk.call(close)
		choose(pair, hits, 4, 1, b"1:/MISSING.GCO", False)
		require(disk.call(selected_file) == 4 and not m.read(LOCKS))


def verify(pair):
	same_request(pair, (FORWARD, BACK, PAGE_REQUEST))
	# Compare application BL operands across callers. The M dispatch
	# comparisons and the display services have their own owners.
	same_request(pair, (0x12ce8, 0x16ad4, 0x4fc8e))
	same_request(pair, (0x12cf6, 0x4fc82))
	same_request(pair, (0x12d46, 0x25a40, 0x25a68))
	same_request(pair, (0x12d7e, 0x25a50))
	require(SELECTED == RETRY_PATH)
	with pair.intercept(*DISPLAY):
		roots(pair)
		paging(pair)
		with from_event(pair) as hits:
			navigate(pair, hits)
			buffers(pair, hits)
