"""Start a cold inspection by touch. Observe actual LCD writes and SD traffic."""
from collections import Counter
from contextlib import contextmanager, ExitStack
from struct import unpack

from cold_job_test import DONE, JOB, LOCKED, POSITION_REPORT, READ_ERRORS, STOPPED, TEMPERATURE, foreground, progress
from cold_start import ColdBoard, Panel, PROFILE, outputs_off, profile_volume, report
from display_leveling import PAGE
from display_network_linked import PanelPixels
from display_print_test import PRINT
from display_prompts import DIALOG
from display_targets_board import caption
from machine import REGS, require
from profile_provider_test import card
from sd_blocks import LOCKS, VOLUME, VOLUMES
from sd_board_browser import STAGES
from sd_board_complete import foreground as refresh
from sd_board_irq import END
from sd_board_mount import Volume
from sd_board_select import CANCEL, OK
from sd_browser_page import NAMES, REVERSE, ROWS, STATE, TYPES
from sd_browser_start import COUNT, CURSOR, DEPTH, LEVELS, PATH, WINDOW
from sd_command_service import SELECTED
from sd_files import FILE
import sd_folder_selection as folders
from sd_independent import Independent, opened
from sd_position import ACTIVE, MOUNTED
from thermal_board_test import IRQS, ROOM, SYSTICK, ThermalBoard, h

KEYS = (b"previous", b"next", b"back", b"folder", b"file", b"options", b"nozzle", b"plate", b"blower", b"done")
FILES, FIRST, BUTTON = (278, 137), (22, 70), (275, 70)
FATAL, CAPTION = 0x200024b8, 0x2000ae04
FAILED = b"Error:SD request failed\r\n"
CARDS = ((1024, 0), (7000, 0x5c), (70000, 0xff))


class PanelBoard(ColdBoard):
	def stop(self, u, pc, width, stage):
		# Observe the scanner argument. The linked C code reads the card.
		site = u.reg_read(REGS[0])
		if site in STAGES:
			require(u.reg_read(REGS[1]) == FILE)
			self.scans.append((site, self.m.string(PATH)))
			return
		super().stop(u, pc, width, stage)

	def update(self):
		outputs_off(self)
		self.check()
		require(self.routed == self.interrupts+Counter(sdio_irq=len(self.served)))
		self.screen.apply(self.m.events)

	def sample(self, point, *, converter=False):
		self.m.events.clear()
		if point is None:
			self.bus.release()
		elif converter:
			self.bus.raw = point
		else:
			self.bus.point(*point)
		stop = self.m.read(h.TICK)+23
		while self.m.read(h.TICK) < stop:
			base = self.clock.first()
			if base != SYSTICK:
				self.m.write(base+16, 1, 2)
			self.interrupt(IRQS[base])
			self.clock.advance(self.m, base)
		self.respond()
		self.run_to_poll(self.resume)
		self.update()

	def touch(self, point, page):
		for aim in (point, point, point, None):
			self.sample(aim)
		require(self.m.read(PAGE, 1) == page, point, page, self.m.read(PAGE, 1))

	def text(self, x, y, label):
		# Check the actual pixels including the last character of each line.
		for code in label:
			require(32 <= code <= 126)
			for j, row in enumerate(self.glyphs[code-32]):
				for i in range(5):
					ink = 0xffff if row & (128 >> i) else 0
					require(self.screen.pixel(x+i, y+j) == ink, label, (x+i, y+j))
			x += 6

	def button(self, word):
		require(self.m.read(PAGE, 1) == 3 and self.m.string(self.m.read(CAPTION)) == word)
		require(self.screen.pixel(250, 84) == 0x4600+(17 if word == b"DONE" else 13))
		self.text(240+(77-6*len(word))//2, 122, word)


@contextmanager
def power(sections, entries, clusters, fill, data, path=JOB, *, volume=None, board=PanelBoard):
	if volume is None:
		volume, _ = profile_volume(sections, entries, clusters, PROFILE, job=(path, data))
	b = board(sections, entries, bytes(2048))
	m = b.m
	with ExitStack() as stack:
		b.connect(stack, Panel(KEYS), volume, dict(volume.blocks), False)
		stack.enter_context(b.watch_memory(fill))
		b.start(fill)
		require(b.stages == [1, 2, 3, 4], b.stages)
		b.screen = PanelPixels()
		b.update()
		refresh([b], "Home")
		b.update()
		require(m.read(PAGE, 1) == 1, m.read(PAGE, 1))
		font = m.read(0x2000cb2c)
		table = unpack("<IIIHHBBB", b.u.mem_read(m.read(font+24), 19))
		require(table[1:] == (0, 0, 32, 126, 5, 6, 1))
		b.glyphs = tuple(bytes(b.u.mem_read(table[0]+7*i, 7)) for i in range(95))
		require(len(set(b.glyphs)) == 95 and b.glyphs[0] == bytes(7))
		image = bytes(b.eeprom)
		yield b
		outputs_off(b)
		# A test can replace the medium after closing the profile.
		require(b.eeprom == image and b.disk.blocks == b.volume.blocks)
		require(not any(t[0] for t in b.disk.transfers) and not b.visits["q5_spi_write"])
		require(b.host_writes["sdio"] == b.served.count(END) and not b.calls)
		require(not m.read(FILE) and not m.read(LOCKS) and not m.read(FILE+ACTIVE, 1))
		require(not any(b.visits["q5_menu_"+page] for page in ("05", "06", "12", "31", "32")))


def prompt(b, path):
	m = b.m
	b.touch(FILES, 2)
	require(m.read(ROWS, 1) == 1 and m.string(NAMES) == path and b.scans)
	b.touch(FIRST, 21)
	require(not m.read(FILE) and not m.read(LOCKS) and m.string(SELECTED) == path)
	b.text(0, 0, b"HOME>FILES>CONFIRM")
	split = 32 if len(path) <= 85 else 50
	lines = [path[3:split], path[split:]] if len(path) > 32 else [path[3:]]
	require(caption(m, DIALOG+10) == b"\n".join(lines))
	for i, line in enumerate(lines):
		b.text((319-6*len(line))//2, 75+7*i, line)


def accept(b, path):
	b.touch(OK, 3)
	require(b.opens[-1] == (path, 1) and b.m.read(PRINT+5, 1) and not b.m.read(FATAL))
	progress(b, 0, 1)
	b.button(b"READING")


def complete(b, data):
	# A final line is still active until the next read returns EOF.
	for i in range(0, len(data), 5):
		foreground(b, POSITION_REPORT)
		b.update()
		progress(b, i+5, 1)
	b.button(b"READING")
	foreground(b, DONE)
	b.update()
	progress(b, len(data), 0, opened=False)
	b.button(b"DONE")
	require(not b.m.read(PRINT+5, 1) and not b.m.read(FATAL))
	count = b.visits["q5_file_close"]
	b.touch(BUTTON, 1)
	require(b.visits["q5_file_close"] == count)


def routes(sections, entries):
	reached = set()
	for n, (clusters, fill) in zip((32, 86, 98), CARDS):
		path = b"1:/"+b"A"*(n-9)+b".gcode"
		require(len(path) == n)
		data = b"M114\n"*2
		with power(sections, entries, clusters, fill, data, path) as b:
			for x in (38, 118, 198):
				b.touch((x, 137), 1)
			prompt(b, path)
			b.touch(CANCEL, 2)
			require(not b.dialogs and not b.m.string(SELECTED))
			b.touch((278, 181), 1)
			for line in (b"M24\n", b"M25\n"):
				report(b, line, FAILED)
				require(b.m.read(FILE+MOUNTED, 1) and b.m.read(VOLUMES+4) == VOLUME)
				require(not b.commands and not b.m.read(PRINT+5, 1))
			prompt(b, path)
			accept(b, path)
			complete(b, data)
			prompt(b, path)
			accept(b, path)
			complete(b, data)
			require(b.opens.count((path, 1)) == 2)
			reached.update(b.visits)
	return dict(boots=3, completed=6, canceled=3, disabled=9, idle_refusals=6, reached=len(reached))


def held_touch(sections, entries):
	# Place EOF on each of the three contact samples and on release.
	# A held press must never acknowledge a page that is still being drawn.
	for clusters, fill in CARDS:
		with power(sections, entries, clusters, fill, b"M114\n"*3) as b:
			for remaining in range(4):
				prompt(b, JOB)
				accept(b, JOB)
				closes = b.visits["q5_file_close"]
				for _ in range(3-remaining):
					foreground(b, POSITION_REPORT)
					b.update()
				for i, point in enumerate((BUTTON, BUTTON, BUTTON, None)):
					b.sample(point)
					expected = POSITION_REPORT if i < remaining else DONE if i == remaining else b""
					require(b.uart[-1] == expected, remaining, i, b.uart[-1])
					require(b.m.read(PAGE, 1) == 3)
				progress(b, 15, 0, opened=False)
				b.button(b"DONE")
				b.touch(BUTTON, 1)
				require(b.visits["q5_file_close"] == closes+1 and not b.m.read(FATAL))
	return dict(boots=3, held=12, acknowledged=12)


def calibration_edges(sections, entries):
	from display_samples import CURRENT
	# These are valid SPI converter values, one count outside each
	# calibrated edge. The touch driver still reports contact.
	with power(sections, entries, 7000, 0x5c, b"M114\n") as b:
		m = b.m
		prompt(b, JOB)
		for page, point in ((21, OK), (3, BUTTON)):
			opens, starts = list(b.opens), b.visits["q5_print_time_start"]
			for axis, raw in ((0, 399), (0, 3837), (1, 211), (1, 3806)):
				for _ in range(3):
					b.sample(point)
				contact = list(b.bus.raw)
				contact[axis] = raw
				b.sample(tuple(contact), converter=True)
				require(m.read(CURRENT+4, 1) == 1 and m.read(PAGE, 1) == page)
				require(("touch", axis, raw) in m.events)
				# Coming back over the button must not rearm the tap.
				for _ in range(3):
					b.sample(point)
				b.sample(None)
				require(m.read(CURRENT+4, 1) == 2 and m.read(PAGE, 1) == page)
				require(b.opens == opens and b.visits["q5_print_time_start"] == starts)
				require(not m.read(FILE) and not m.read(LOCKS))
			if page == 21:
				accept(b, JOB)
				for text in (POSITION_REPORT, DONE):
					foreground(b, text)
					b.update()
				b.button(b"DONE")
			else:
				b.button(b"DONE")
				b.touch(BUTTON, 1)
	return dict(boots=1, outside=8, reentered=8, accepted=2)


class ConverterGroup:
	# The converter reads each axis twice per sample, once for the
	# SPI response and once to log it. Count complete bus transactions.
	def __init__(self, m, pair, axis, spread):
		other = list(pair)
		other[axis] += spread
		self.pairs = [pair, tuple(other)]*2
		self.m = m

	def __getitem__(self, axis):
		n = sum(event[:2] == ("touch", axis) for event in self.m.events)
		return self.pairs[min(n, 3)][axis]


def filter_groups(sections, entries):
	from display_samples import CURRENT
	for axis in (0, 1):
		with power(sections, entries, 1024, 0x5c, b"M114\n") as b:
			m = b.m
			# One foreground pass may sample the converter more than
			# once. Observe the first status before later stable groups.
			states = []
			def status(cpu, pc, width, data):
				states.append(m.read(CURRENT+4, 1))
			b.at(entries["q5_touch_status"], status)
			b.u.ctl_flush_tb()
			prompt(b, JOB)
			for page, point in ((21, OK), (3, BUTTON)):
				opens, starts = list(b.opens), b.visits["q5_print_time_start"]
				for spread in (51, 50):
					for _ in range(3):
						b.sample(point)
					group = ConverterGroup(m, b.bus.raw, axis, spread)
					states.clear()
					b.sample(group, converter=True)
					words = [e for e in m.events if e[0] == "touch"]
					require(words[:8] == [("touch", i, p[i]) for p in group.pairs for i in range(2)])
					require(m.read(PAGE, 1) == page and not m.read(FILE) and not m.read(LOCKS))
					require(states and states[0] == (2 if spread == 51 else 1), states)
					if spread == 51:
						# Return to the same button without lifting first.
						for _ in range(3):
							b.sample(point)
						b.sample(None)
						require(m.read(PAGE, 1) == page and b.opens == opens)
						require(b.visits["q5_print_time_start"] == starts)
				# A spread of 50 is still a valid press. A true release
				# must be sufficient to accept it.
				b.sample(None)
				if page == 21:
					require(m.read(PAGE, 1) == 3 and b.opens == opens+[(JOB, 1)])
					b.button(b"READING")
					for text in (POSITION_REPORT, DONE):
						foreground(b, text)
						b.update()
					b.button(b"DONE")
				else:
					require(m.read(PAGE, 1) == 1)
	return dict(boots=2, rejected=4, reentered=4, accepted=4)


def confirmation_slides(sections, entries):
	# A move of one pixel can be lost before the widget sees it.
	# Require all mapped positions in the contact to stay on OK.
	inside, gap, edge, adjacent = (100, 142), (162, 142), (149, 142), (150, 142)
	routes = ((gap, inside), (inside, gap), (inside, gap, inside),
		(adjacent, edge), (edge, adjacent, edge))
	with power(sections, entries, 7000, 0x5c, b"M114\n") as b:
		prompt(b, JOB)
		m = b.m
		initial = list(b.opens)
		before = b.visits.copy()
		for route in routes:
			for point in route:
				for _ in range(3):
					b.sample(point)
			b.sample(None)
			require(m.read(PAGE, 1) == 21 and m.string(SELECTED) == JOB, route)
			require(b.opens == initial and not m.read(FILE) and not m.read(LOCKS))
			require(not m.read(FILE+ACTIVE, 1) and not m.read(PRINT+5, 1))
			b.text(0, 0, b"HOME>FILES>CONFIRM")
		visits = b.visits-before
		require(not visits["q5_print_time_start"] and not visits["q5_menu_03"])
		b.touch(CANCEL, 2)
		require(b.opens == initial)
		b.touch(FIRST, 21)
		b.touch(edge, 3)
		require(b.opens == initial+[(JOB, 1)] and m.read(PRINT+5, 1))
		complete(b, b"M114\n")
	return dict(boots=1, ignored=len(routes), accepted=1, canceled=1)


def slides(sections, entries):
	inside, outside = (248, 70), (230, 70)
	with power(sections, entries, 7000, 0x5c, b"M114\n") as b:
		for route in ((outside, inside), (inside, outside), (inside, outside, inside)):
			prompt(b, JOB)
			accept(b, JOB)
			for text in (POSITION_REPORT, DONE):
				foreground(b, text)
				b.update()
			b.button(b"DONE")
			for point in route:
				for _ in range(3):
					b.sample(point)
			b.sample(None)
			b.button(b"DONE")
			b.touch(inside, 1)
	return dict(boots=1, ignored=3, accepted=3)


def stopped_home(b, directory):
	m = b.m
	require(m.read(PAGE, 1) == 1 and (m.read(STATE, 1) == 3) == directory)
	reason = b"SD directory read failed" if directory else b"Inspection stopped"
	require(m.read(FATAL) and m.string(m.read(FATAL)) == reason)
	require(not m.read(FILE) and not m.read(LOCKS) and not m.read(FILE+ACTIVE, 1))
	require(not m.read(FILE+MOUNTED, 1) and not m.read(VOLUMES+4))
	require(not m.read(DIALOG, 1) and not m.read(DIALOG+4, 2))
	require(not m.read(DIALOG+12, 4))
	require(not m.read(CURSOR) and not m.read(COUNT) and not m.read(WINDOW, 2))
	require(not m.read(DEPTH, 1) and not m.read(REVERSE, 1) and not m.read(ROWS, 1))
	for address, length in ((LEVELS, 120), (PATH, 100), (SELECTED, 150), (NAMES, 1000), (TYPES, 5)):
		require(bytes(b.u.mem_read(address, length)) == bytes(length), hex(address))
	b.text(10, 210, b"SD ERROR - RESET" if directory else b"STOPPED - RESET")


def idle_stops(sections, entries):
	# Deliver a serial stop in the foreground pass that releases a button.
	# Neither an old selection nor the new page may initiate another scan.
	for (clusters, fill), page, points in zip(CARDS, (1, 2, 21), (
			(FILES, None), (FIRST, (278, 181)), (CANCEL, OK)), strict=True):
		for line, point in zip((b"M81\n", b"M112\n"), points, strict=True):
			with power(sections, entries, clusters, fill, b"M114\n"*8) as b:
				ThermalBoard.elapsed(b, ROOM, ROOM)
				b.update()
				if page != 1:
					b.touch(FILES, 2)
				report(b, b"M23 PRINT.GCO\n", b" Size:40\r\nFile selected\r\n")
				b.update()
				if page == 21:
					b.touch(FIRST, 21)
				require(b.m.read(PAGE, 1) == page and b.m.string(SELECTED) == JOB)
				require(bool(b.m.read(FILE)) == (page != 21))
				before = b.visits.copy()
				reads = len(b.served)
				if point:
					for _ in range(3):
						b.sample(point)
					b.queue_serial(line)
					b.sample(None)
					require(b.uart[-1] == STOPPED+b"ok 0\r\n")
				else:
					b.send(line)
					b.update()
					require(b.uart[-1] == line+STOPPED+b"ok 0\r\n")
				stopped_home(b, False)
				b.touch(CANCEL, 1)
				b.touch(FILES, 1)
				b.send(b"M32 PRINT.GCO\n")
				require(b.uart[-1] == b"M32 PRINT.GCO\n"+LOCKED)
				report(b, b"M105\n", TEMPERATURE)
				b.update()
				stopped_home(b, False)
				visits = b.visits-before
				require(visits["q5_file_close"] == (page != 21))
				require(len(b.served) == reads and not visits["q5_browser_page"])
				require(not visits["q5_file_open"] and not visits["q5_menu_03"])
	return dict(boots=6, stopped=6, simultaneous=5, closed=4)


def directory_errors(sections, entries):
	# All four SDIO read errors, both directions, before the first row
	# and after a valid record. The idle reader has a namesake in MODELS.
	for clusters, fill in CARDS:
		vol, _ = folders.media(sections, entries, clusters, folders.MODELS)
		for i, flag in enumerate(READ_ERRORS):
			previous, partial = divmod(i, 2)
			with power(sections, entries, clusters, fill, None, volume=vol) as b:
				ThermalBoard.elapsed(b, ROOM, ROOM)
				b.update()
				b.touch(FILES, 2)
				b.touch(FIRST, 2)
				if previous:
					b.touch(folders.NEXT, 2)
				folders.page(b, folders.MODELS, folders.SHORT if previous else folders.FULL)
				report(b, b"M23 SECOND.GCO\n", folders.SELECT)
				b.update()
				require(b.m.read(FILE) == b.m.read(LOCKS) == VOLUME)
				for _ in range(3):
					b.sample(folders.PREV if previous else folders.NEXT)
				before = b.visits.copy()
				b.failure, b.fault = len(b.served)+partial, flag
				# The command reaches the input queue before the release
				# is processed. Returning Home must not start this file.
				if partial:
					b.queue_serial(b"M32 SECOND.GCO\n")
				b.sample(None)
				reply = b"Error:SD directory read failed\r\n"
				if partial:
					reply = b"ok 0\r\n"+reply+b"Error:Inspection stopped. Reset required\r\n"
				require(b.uart[-1] == reply, b.uart[-1])
				stopped_home(b, True)
				b.touch(FIRST, 1)
				b.touch(FILES, 1)
				b.send(b"M24\n")
				require(b.uart[-1] == b"M24\n"+LOCKED)
				report(b, b"M105\n", TEMPERATURE)
				b.update()
				stopped_home(b, True)
				require(len(b.served) == b.failure+1 and b.served[-1] == flag)
				visits = b.visits-before
				require(visits["q5_file_close"] == 1)
				require(not any(visits[k] for k in ("q5_file_open", "q5_menu_03", "q5_print_time_start")))
	return dict(boots=12, cleared=12, pending=6, followups=12)


def stopped(b, at, consumed=0):
	m = b.m
	progress(b, at, 0, opened=False, consumed=consumed)
	require(m.string(m.read(FATAL)) == b"Inspection stopped" and not m.read(PRINT+5, 1))
	b.button(b"STOPPED")
	b.touch(BUTTON, 3)
	b.send(b"M24\n")
	b.update()
	require(b.uart[-1] == b"M24\n"+LOCKED and b.opens.count((JOB, 1)) == 1)
	progress(b, at, 0, opened=False, consumed=consumed)
	b.button(b"STOPPED")


def failures(sections, entries):
	# A final M81 consumes the last byte. The end mark, the read error
	# and the emergency command must all leave a stopped page.
	for end, at, consumed in ((b"M81\n", 9, 0), (b"M112\nM114\n", 10, 0), (b"\xff", 5, 1)):
		with power(sections, entries, 1024, 0x55, b"M114\n"+end) as b:
			prompt(b, JOB)
			accept(b, JOB)
			foreground(b, POSITION_REPORT)
			b.update()
			foreground(b, STOPPED)
			b.update()
			stopped(b, at, consumed)
	for flag in READ_ERRORS:
		with power(sections, entries, 70000, 0xff, b"M114\n") as b:
			prompt(b, JOB)
			accept(b, JOB)
			b.failure, b.fault = len(b.served), flag
			foreground(b, STOPPED)
			b.update()
			require(b.served[-1] == flag and len(b.served) == b.failure+1)
			stopped(b, 0)
	return dict(boots=7, file_stops=3, read_errors=len(READ_ERRORS))


def sensors(sections, entries):
	for hot, bed in ((4092, ROOM), (ROOM, 744)):
		with power(sections, entries, 7000, 0x5c, b"M114\n"*32) as b:
			prompt(b, JOB)
			accept(b, JOB)
			for period in range(1, 12):
				ThermalBoard.elapsed(b, hot, bed)
				b.update()
				if period <= 10:
					require(not b.m.read(h.NOTICE, 1))
					progress(b, 5*period, 1)
				else:
					require(b.m.read(h.NOTICE, 1) and b"sensor defect" in b.uart[-1])
					require(b.uart[-1].endswith(STOPPED))
			# The sensor check runs after the GUI pump. Close immediately.
			# The next foreground pass must draw the new button.
			progress(b, 55, 0, opened=False)
			require(b.m.string(b.m.read(CAPTION)) == b"STOPPED" and b.m.read(FATAL))
			foreground(b, b"")
			b.update()
			stopped(b, 55)
	return dict(boots=2, stopped=2)


def serial(sections, entries):
	for mode, (clusters, fill) in zip(("touch", "select", "direct"), CARDS):
		with power(sections, entries, clusters, fill, b"M114\n"*48) as b:
			m = b.m
			ThermalBoard.elapsed(b, ROOM, ROOM)
			b.update()
			if mode == "touch":
				b.touch(FILES, 2)
				report(b, b"M32 PRINT.GCO\n", FAILED)
				b.touch(FIRST, 21)
				report(b, b"M23 PRINT.GCO\n", FAILED)
				require(not m.read(FILE) and not b.commands and m.string(SELECTED) == JOB)
				accept(b, JOB)
			else:
				if mode == "select":
					report(b, b"M23 PRINT.GCO\n", b" Size:240\r\nFile selected\r\n")
					report(b, b"M24\n", b"")
				else:
					report(b, b"M32 PRINT.GCO\n", b"")
				b.update()
				b.button(b"READING")
			foreground(b, POSITION_REPORT)
			b.update()
			progress(b, 5, 1)
			report(b, b"M24\n", FAILED)
			report(b, b"M25\n", b"")
			b.update()
			b.button(b"PAUSED")
			require(not m.read(PRINT+5, 1))
			b.touch(BUTTON, 3)
			for line in (b"M25\n", b"M32 PRINT.GCO\n", b"M23 PRINT.GCO\n"):
				report(b, line, FAILED)
			report(b, b"M27\n", b"SD printing byte 5/240\r\n")
			progress(b, 5, 2)
			report(b, b"M24\n", b"")
			b.update()
			b.button(b"READING")
			require(m.read(PRINT+5, 1))
			foreground(b, POSITION_REPORT)
			b.update()
			progress(b, 10, 1)
			if mode == "touch":
				report(b, b"M25\n", b"")
				b.update()
				progress(b, 10, 2)
			if mode == "direct":
				b.send(b"M112\n")
				require(b.uart[-1] == b"M112\n"+STOPPED+b"ok 0\r\n")
			else:
				report(b, b"M22\n", STOPPED)
			b.update()
			if mode != "direct":
				require(not m.read(FILE+MOUNTED, 1))
			stopped(b, 10)
			report(b, b"M105\n", TEMPERATURE)
	return dict(boots=3, paused=3, resumed=3, released=2, emergency=1)


def mixed_volume(sections, entries, clusters):
	# Form a valid VFAT long entry, a short entry and a supported job.
	# Change only name bytes on the separate generated card before reset.
	fs, _ = card(Independent(sections, entries), clusters, 2, PROFILE)
	for path in (b"1:/ID-X-long.gcode", b"1:/BAD.GCO", JOB):
		require(not fs.call(opened, path, 7))
		fs.write(b"M114\n" if path == JOB else b"M105\n")
		fs.close()
	volume = Volume(clusters, 1, 0)
	volume.blocks = dict(fs.disks[0].blocks)
	changed = []
	for sector, data in volume.blocks.items():
		block = bytearray(data)
		for p in range(0, 512, 32):
			if block[p+11] == 15 and block[p+1:p+9] == "ID-X".encode("utf-16le"):
				block[p+7:p+9] = b"\x00\x4e"
				changed.append("long")
			elif block[p:p+11] == b"BAD     GCO":
				block[p] = 0xe9
				changed.append("short")
		volume.blocks[sector] = bytes(block)
	require(sorted(changed) == ["long", "short"], changed)
	return volume


def filenames(sections, entries):
	for clusters, fill in CARDS:
		vol = mixed_volume(sections, entries, clusters)
		with power(sections, entries, clusters, fill, None, volume=vol) as b:
			report(b, b"M20\n", b"Begin file list\r\nQ5.CFG\r\nrobin_nano_config.txt\r\nPRINT.GCO\r\nEnd file list\r\n")
			prompt(b, JOB)
			accept(b, JOB)
			complete(b, b"M114\n")
	return dict(boots=3, skipped=6, selected=3)


def verify(sections, entries):
	from inspection_memory_test import measure
	from inspection_mount_test import verify as check_mount
	tests = (routes, failures, sensors, serial, filenames, held_touch, slides,
		confirmation_slides, calibration_edges, filter_groups, directory_errors, idle_stops)
	results = {test.__name__: test(sections, entries) for test in tests}
	results["memory"] = measure(sections, entries)
	results["mount"] = check_mount(sections, entries)
	return results
