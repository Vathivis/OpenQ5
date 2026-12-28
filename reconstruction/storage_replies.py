"""Supply replies at application call sites and compare the callers through return."""
from contextlib import contextmanager, ExitStack
from itertools import product
from struct import pack, unpack

from elftools.elf.elffile import ELFFile
import unicorn as uc
from unicorn import arm_const as arm

import build
from display_confirm import DIALOG, EXTERNAL, MENU, MENU_SERVICES, MIRROR, UI, setup as dialog_setup
from display_dispatch_test import FLAGS
from display_leveling import menu_fixture, release
from machine import FLASH, REGS, require
from sd_browser_event import BACK, FORWARD, MESSAGE, SERVICES, buttons
from sd_browser_page import (CALLS, CURSOR, DEPTH, LEVELS, NAMES, PATH, ROWS, STATE, TYPES,
	check_render, screen)
from sd_command_service import SELECTED
from sd_files import FILE
import sd_receiver_retry as retry
import stop_test as stop

FATAL, RETRY, PAGE, NEXT, PREVIOUS, REMOVE, MOUNT, SELECT, RECOVER, START = range(8, 18)
SITES = {
	FATAL: 0x29b38, RETRY: retry.SITE, PAGE: 0x4794c, NEXT: FORWARD, PREVIOUS: BACK,
	REMOVE: 0x4fc82, MOUNT: 0x4fc8e, SELECT: 0x25a40, RECOVER: 0x25a68, START: 0x25a50,
}


def request(m, original, site=None):
	a, b, mode = (m.cpu.reg_read(reg) for reg in REGS[:3])
	if original:
		state, path = a, b
	else:
		site, state = a, b
		if site in (SELECT, RECOVER):
			state, path, mode, _ = unpack("<4I", m.cpu.mem_read(b, 16))
	require(state == FILE, site, hex(state))
	if site in (SELECT, RECOVER):
		require(path == SELECTED and mode == 0)
		m.events.append(("request", site, state, m.string(path), mode))
	else:
		m.events.append(("request", site, state))
	return site


@contextmanager
def replies(pair, sites, response):
	"""Skip each original BL. Return to the application with the same supplied state."""
	def handle(u, pc, size, data):
		m, site = data
		original = m is pair.original
		if original:
			require(size == 4 and pc == FLASH+SITES[site])
			m.boundary_hits[pc-FLASH] += 1
		site = request(m, original, site)
		require(site in sites, site)
		result = response(m, site)
		if original:
			u.reg_write(REGS[0], result if result is not None else 0x3497)
			u.reg_write(arm.UC_ARM_REG_PC, (pc+4) | 1)
		else:
			if site in (SELECT, RECOVER):
				m.write(u.reg_read(REGS[1])+12, result)
			u.reg_write(REGS[0], 1)
			u.reg_write(arm.UC_ARM_REG_PC, u.reg_read(arm.UC_ARM_REG_LR))

	with (build.OUT/"compare.elf").open("rb") as stream:
		symbol, = ELFFile(stream).get_section_by_name(".symtab").get_symbol_by_name("openq5_resume")
		adapter = symbol["st_value"] & ~1
	with ExitStack() as cleanup:
		for m in pair.machines:
			cleanup.callback(m.cpu.ctl_flush_tb)
			stops = [(FLASH+SITES[s], s) for s in sites] if m is pair.original else [(adapter, None)]
			for pc, site in stops:
				h = m.cpu.hook_add(uc.UC_HOOK_CODE, handle, (m, site), pc, pc)
				cleanup.callback(m.cpu.hook_del, h)
			m.cpu.ctl_flush_tb()
		yield


def actions(pair):
	pair.reset()
	with menu_fixture(pair, {"millis": 0}) as results, replies(pair, (REMOVE, MOUNT), lambda m, site: None):
		for (action, site), now in product(((1016, REMOVE), (1017, MOUNT)), (0, 1, 0xffff8acf, 0xffff8ad0, 0xffffffff)):
			results["millis"] = now
			pair.write(FLAGS+4, 33)
			pair.call("ui_action", 0x2000bea0, action, 0)
			require(pair.original.events == [("request", site, FILE), ("millis",)])
			require(pair.original.read(FLAGS+4) == (now+30000) & 0xffffffff)


def dialogs(pair):
	def reply(m, site):
		if site == START:
			require(not m.read(DIALOG+1, 1))
			m.write(FILE+0x46c, active, 1)
		else:
			m.write(FILE+0x460, 0x1234)
			return result

	calls = dict(MENU_SERVICES, **EXTERNAL, resume_position=1, file_seek=2, resume_print=1, menu_06=0)
	pair.reset()
	with menu_fixture(pair, calls) as answers, replies(pair, (SELECT, RECOVER, START), reply):
		dialog_setup(pair)
		for kind, result, marker, active, status, seek in product((1, 2), (0, 1, 2, 0xffffffff),
				(0, 0xa8, 0xa9), (0, 1, 2), (0, 0x7fffffff, 0x80000000, 0xffffffff), (0, 17)):
			answers.update(file_seek=seek, resume_print=status)
			pair.write(DIALOG, bytes((kind, 1, 0, 0))+pack("<6h", 3, 4, 5, 0, 6, 9))
			pair.write(MIRROR+0x44c, marker, 1)
			pair.write(0x20009a24, 9, 1)
			pair.write(MENU, b"\x7f"*52)
			pair.write(UI+0x1d8, active, 1)
			pair.write(SELECTED, b"1:/A.GCO\0")
			pair.write(FILE+0x46c, 0, 1)
			release(pair, "dialog_event", 6)
			m = pair.original
			selected = ("request", SELECT if kind == 1 else RECOVER, FILE, b"1:/A.GCO", 0)
			tail = m.events[m.events.index(selected)+1:]
			if kind == 1:
				require(tail == ([("request", START, FILE)] if result else []))
				require(m.read(FILE+0x46c, 1) == (active if result else 0))
			else:
				ready = result and not (marker == 0xa8 and status >> 31)
				expected = [("dialog_screen", 2)]
				if result:
					expected = [("resume_position", FILE), ("file_seek", FILE, 0x1234)]
					if marker == 0xa8:
						expected.append(("resume_print", FILE))
					if ready:
						expected.append(("menu_06",))
				require(tail == expected, tail, expected)
				require(m.read(0x20009a24, 1) == (4 if ready else 9))
				require(m.read(MENU, 51) == (3 if ready else 1))


def fatal(pair):
	def response(m, site):
		require(m.read(stop.FATAL) == stop.MESSAGE)
		m.write(stop.ACTIVE, after, 1)
		m.write(stop.MOTION+0xe0, z)

	def move(m, x, y, z, e):
		m.events.append(("move", x, y, z, e))

	with pair.intercept("buffer_write", "nv_read", "nv_write", "wait_motion", "relative_move"), \
			replies(pair, (FATAL,), response):
		for buffered, active, after, flags, z in product((False, True), (1, 2, 255), (0, 1), (0, 1, 0x800),
				(stop.bits(185)-1, stop.bits(185), stop.bits(185)+1, 0x7fc00000)):
			stop.fixture(pair, buffered)
			pair.write(stop.ACTIVE, active, 1)
			pair.write(stop.FLAGS, flags, 2)
			pair.write(stop.MOTION+0x1a4, stop.bits(10))
			pair.write(stop.MOTION+0x1a8, stop.bits(190))
			pair.write(stop.MOTION+0x34, stop.bits(80.25))
			pair.write(stop.MOTION+0xc4, stop.bits(50))
			pair.mock("relative_move", move)
			pair.mock("wait_motion", lambda m, *_: m.events.append(("wait",)))
			pair.call("fatal_stop", stop.MESSAGE, limit=500000)
			m = pair.original
			want = [("request", FATAL, FILE)]
			if z < stop.bits(185):
				want.append(("move", 0, 0, 802, 0))
			want.append(("wait",))
			require([e for e in m.events if e[0] in ("request", "move", "wait")] == want)
			require(m.read(stop.FATAL) == stop.MESSAGE and m.read(stop.ACTIVE, 1) == after)
			require(b"fatal:Test error" in stop.reports.output(m) and b"heaters disabled" in stop.reports.output(m))
			require([m.read(h+12) for h in stop.HEATERS] == [stop.bits(t) for t in stop.TARGETS])


def browsing(pair):
	# A reply can skip a directory record, append one name or end the scan.
	# Keep the expected next cursor independent of the C loop on each side.
	def reply(m, site):
		index = sum(e[0] == "request" for e in m.events)-1
		require(site == wanted and index < len(records))
		cursor = max(0, first-index) if reverse else (first+index) & 0xffffffff
		require(m.read(CURSOR) == cursor)
		row = m.read(ROWS, 1)
		require(row == records[:index].count(1))
		m.write(STATE, records[index], 1)
		if records[index] == 1:
			slot = 4-row if reverse else row
			m.write(NAMES+200*slot, b"1:/File-%d.gco\0" % slot)
			m.write(TYPES+slot, row % 2, 1)
			m.write(ROWS, row+1, 1)

	for wanted in (PAGE, NEXT, PREVIOUS):
		pair.reset()
		reverse = wanted == PREVIOUS
		services = CALLS if wanted == PAGE else SERVICES
		with pair.intercept(*services), replies(pair, (wanted,), reply):
			screen(pair, services)
			for size, skip, depth, bound, labels in product(range(6), (0, 1, 3), (0, 9), (0, 1), (0, 1)):
				if wanted == PAGE and depth and not size:
					continue
				records = [0]*skip+[1]*size
				if size < 5:
					records.append(2)
				level = LEVELS+depth*12
				start = (4 if reverse else 0xfffffffe) if bound else 12
				last = 0x7fffffff if bound else 18
				pair.write(DEPTH, depth, 1)
				pair.write(PATH, b"1:\0")
				pair.write(UI+0x1ed, labels, 1)
				pair.write(level, pack("<III", start, last, 2))
				buttons(pair)
				if wanted == PAGE:
					first = start
					pair.call("browser_page")
				else:
					first = start-1 if reverse else last+1
					pair.write(MESSAGE, pack("<IHHI", 38, 71, 0x8001+reverse, 2))
					pair.call("browser_event", MESSAGE)
				m = pair.original
				require(m.events.count(("request", wanted, FILE)) == len(records))
				require(m.read(CURSOR) == (max(0, first-len(records)) if reverse else (first+len(records)) & 0xffffffff))
				if size:
					check_render(m, size, reverse)
				if wanted != PAGE:
					change = (-1 if reverse else 1) if size else 0
					require(m.read(level+8) == 2+change)
					if not reverse and size < 5:
						require(not m.read(level+4))


def retry_request(pair, session, state, sector, attempts, cancel):
	def reply(m, site):
		card = cards[m]
		require(card.starts == 2 and not any(card.replies.values()))
		count = m.events.count(("request", RETRY, FILE))
		require(count <= attempts)
		require([e[0] for e in m.events[-5:-1]] == list(retry.SERVICES))
		if count == attempts and cancel:
			m.write(FILE+retry.ACTIVE, 0, 1)
			return
		card.starts = 0
		if count == attempts:
			# Restore the selected path or remove the transfer fault.
			m.write(SELECTED, retry.CFG+b"\0")
			card.failure = "byte"
			if state == "byte":
				# This job begins with 0xff. Supply a position past that byte.
				m.write(FILE+retry.OFFSET, 1)

	def service(name):
		def action(m, *_):
			m.events.append((name, m.read(FILE+retry.OFFSET), m.read(retry.POSITION), m.read(retry.HEAD+2, 1)))
		return action

	for name in retry.SERVICES:
		pair.mock(name, service(name))
	cards = {disk.m: retry.Media(disk, state, sector) for disk in session.media}
	with ExitStack() as cleanup:
		for m, card in cards.items():
			cleanup.callback(m.cpu.ctl_flush_tb)
			cleanup.callback(m.cpu.hook_del, card.attach(pair))
		with replies(pair, (RETRY,), reply):
			pair.call("receive_commands", limit=6000000)
	for m, card in cards.items():
		require(not any(card.replies.values()))
		require(m.events.count(("request", RETRY, FILE)) == attempts)
		commands = retry.command_list(e for e in m.events if e[0] == "write")
		identify = card.card.commands
		require(sum(commands[i:i+len(identify)] == identify for i in range(len(commands))) == 2*(attempts+int(not cancel)))


def retries(pair):
	with pair.intercept(*retry.SERVICES, *retry.OUTPUTS):
		for clusters, kind, state, attempts, cancel in product((1000, 5000, 90000), (0, 2),
				("absent", "persistent", "byte"), (1, 3), (False, True)):
			lines = (b"\xff" if state == "byte" else b"")+retry.MOVE+retry.TRAILER*2
			session, job, _ = retry.prepare(pair, clusters, kind, 2, 0, lines, recovery=False)
			m = pair.original
			require(session.call(retry.opened) == 0)
			sector = session.data+(m.read(FILE+16)-2)*2
			session.call(retry.seek, 0)
			pair.write(SELECTED, (b"1:/MISSING.GCO" if state == "absent" else retry.CFG)+b"\0")
			pair.write(FILE+0x45c, len(job))
			pair.write(FILE+retry.OFFSET, 0)
			pair.write(FILE+retry.ACTIVE, 1, 1)
			session.call(retry_request, session, state, sector, attempts, cancel)
			require(m.read(retry.PENDING, 1) == int(not cancel))
			if cancel:
				require(not m.read(FILE+retry.ACTIVE, 1) and not m.read(retry.HEAD+2, 2))
			else:
				require(m.read(retry.SLOT+8, 2) == 1)
				require(tuple(m.read(retry.SLOT+i) for i in (12, 16, 24)) == retry.GOOD)
				require(m.read(retry.POSITION) == m.read(FILE+retry.OFFSET) == len(retry.MOVE)+1+(state == "byte"))
			if m.read(FILE):
				session.call(retry.close)
			require(not m.read(retry.LOCKS))


def verify(pair):
	actions(pair)
	dialogs(pair)
	fatal(pair)
	browsing(pair)
	retries(pair)
