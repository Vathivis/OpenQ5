"""Use the print screen to close a job before or after the final SD read."""
from itertools import product
from struct import pack

import unicorn as uc

from machine import FLASH, REGS, require
from sd_blocks import LOCKS, VOLUME
from sd_browser_event import MESSAGE
from sd_browser_start import MENU, UI, mock_calls
from sd_files import FILE, POSITION
from sd_main_loop import TIME, run
from sd_open import close, opened
from sd_position import ACTIVE, OFFSET, RECORD
from sd_print_link import MOVE, SPEED, advance, initialize, main_section
from sd_receiver_retry import Media
from sd_resume_link import RECOVERY
from sd_scan import PENDING, SLOT, text

WINDOW, OPTIONS = TIME+10, TIME+16
DISPLAY = dict(window_valid=1, window_delete=1, menu_01=0, menu_05=0, text_background=1)


def release(pair):
	def observe(cpu, pc, size, m):
		require(cpu.reg_read(REGS[0]) == FILE)
		m.events.append(("close", m.read(FILE+OFFSET), m.read(POSITION)))

	hooks = []
	try:
		for m, pc in zip(pair.machines, (FLASH+0x2e172, pair.entries["q5_file_close"])):
			hooks.append((m.cpu, m.cpu.hook_add(uc.UC_HOOK_CODE, observe, m, pc, pc)))
			m.cpu.ctl_flush_tb()
		pair.call("menu_03_event", MESSAGE, limit=2000000)
	finally:
		for cpu, hook in hooks:
			cpu.hook_del(hook)
			cpu.ctl_flush_tb()


def retry(pair, disk, view, hits):
	# A read of sector two fails once, fifteen bytes into the first line.
	# Keep the real receiver and re-identification sequence in this loop pass.
	sector = disk.data+2*(pair.original.read(FILE+16)-2)+1
	cards = [Media(medium, "once", sector) for medium in disk.media]
	hooks = []
	try:
		for card in cards:
			hooks.append((card.disk.m.cpu, card.attach(pair)))
		run(view, hits)
	finally:
		for cpu, hook in hooks:
			cpu.hook_del(hook)
			cpu.ctl_flush_tb()
	for card in cards:
		require(card.starts == 2 and card.hits == 1 and not any(card.replies.values()))


def check(pair, view, hits, clusters, kind, phase, state, valid):
	first = MOVE+b"\n"
	last = SPEED.ljust(14, b" ")+b"\n"
	start = 497
	disk, job, chips = initialize(pair, clusters, kind, 2, start, first+last)
	m = pair.original
	fault = phase in ("retry", "retry_done")
	finished = phase in ("done", "stale", "retry_done")
	if fault:
		disk.call(retry, disk, view, hits)
		require(m.read(POSITION) == len(job)-len(last) and m.read(FILE+OFFSET) == len(job))
		require(("dispatch_g", SLOT) in m.events)
	else:
		advance(disk, view, hits)
		require(m.read(POSITION) == start+len(first) and ("dispatch_g", SLOT) in m.events)
		if phase != "middle":
			advance(disk, view, hits)
			require(m.read(POSITION) == len(job) and ("dispatch_m", SLOT) in m.events)
	if finished:
		disk.call(lambda p: run(view, hits))
		require(b"Done printing file" in text(m) and ("dispatch_m", SLOT) not in m.events)
	require(m.read(POSITION) == len(job)-(15 if fault or phase == "middle" else 0))
	require(not m.read(PENDING, 1) and m.read(FILE+ACTIVE, 1) == int(not finished))
	require(m.read(RECORD, 1) == chips[m][0x44c] == chips[pair.rewrite][0x44c] == (0xa9 if finished else 0xa7))
	require(m.read(FILE) == VOLUME and m.read(LOCKS) == VOLUME)

	saved_id = m.read(FILE+4, 2)
	if phase == "stale":
		pair.write(FILE+4, saved_id ^ 1, 2)
	mock_calls(pair, DISPLAY, {"window_valid": valid})
	pair.write(WINDOW, 0x9abc, 2)
	pair.write(OPTIONS, 0xfff0, 2)
	pair.write(MESSAGE, pack("<IHhI", 38, 9, -16, 2))
	pair.write(UI+0xfb, pack("<BH", state, 0x1234))
	pair.write(UI+0xf4, 17, 1)
	disk.call(release)
	equal = phase != "middle"
	want = [("close", len(job), len(job)-(15 if fault else 0))] if equal else []
	require([e for e in m.events if e[0] == "close"] == want)
	require(m.events.count(("window_delete", 0xffff9abc)) == valid)
	require(m.events[-1] == (("menu_01",) if equal else ("menu_05",)))
	require(m.read(MENU+52, 1) == 3)
	cleared = state == 1 and equal
	require(m.read(UI+0xf4, 1) == (0 if cleared else 17))
	require(m.read(UI+0xfb, 3) == (0 if cleared else state+0x123400))
	# Even when the controller rejects a stale object, the caller goes home.
	remains = phase in ("middle", "stale")
	require(m.read(FILE) == m.read(LOCKS) == (VOLUME if remains else 0))
	if remains:
		pair.write(FILE+4, saved_id, 2)
		disk.call(close)
	require(disk.call(opened, RECOVERY) == (4 if finished else 0))
	if not finished:
		disk.call(close)
	require(not m.read(LOCKS))


def verify(pair):
	with main_section(pair) as (view, hits), pair.intercept("window_valid", "window_delete", "menu_05"):
		for args in product((1000, 5000, 90000), (0, 2),
				("middle", "last", "done", "stale", "retry", "retry_done"), (0, 1, 2), (0, 1)):
			check(pair, view, hits, *args)
