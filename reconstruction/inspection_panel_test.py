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
from sd_browser_page import NAMES, ROWS
from sd_browser_start import PATH
from sd_command_service import SELECTED
from sd_files import FILE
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

	def touch(self, point, page):
		for aim in (point, point, point, None):
			self.m.events.clear()
			if aim is None:
				self.bus.release()
			else:
				self.bus.point(*aim)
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
def power(sections, entries, clusters, fill, data, path=JOB, *, volume=None):
	if volume is None:
		volume, _ = profile_volume(sections, entries, clusters, PROFILE, job=(path, data))
	b = PanelBoard(sections, entries, bytes(2048))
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
		require(b.eeprom == image and b.disk.blocks == volume.blocks)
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
	return {test.__name__: test(sections, entries) for test in (routes, failures, sensors, serial, filenames)}
