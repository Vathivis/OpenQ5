"""Run reset to motion and a saved settings change with register-level devices."""
from collections import Counter
from contextlib import contextmanager, ExitStack
from pathlib import Path
from struct import pack

import unicorn as uc

import board_link as bl
from display_bus import lcd, DATA, PANEL
from display_leveling import PAGE
from display_panel_linked import CAL, HOME_SMALL, HOME_KEYS, test_flash, image_counts
from display_flash_linked import SerialFlash
from display_resources_linked import PanelResources
from eeprom_device import EEPROM
from lcd_setup_test import fsmc
from machine import FLASH, Machine, require, difference

REFERENCE = Path(__file__).with_name("device_reference.tsv")
STEPS = 0x20001f44
SAVED = pack("<3f", 81.25, 81.25, 81.25)
MOVE = (b"M115", b"M114", b"M105", b"G92 X40 Y40 Z5", b"G1 X41 Y42 Z6 F1500", b"M400", b"M114")
CHANGE = (b"M92 X81.25 Y81.25 Z81.25", b"M500", b"M92 X90 Y90 Z90", b"M501", b"M114")
NOTIFY = (b"M104 S185", b"M140 S55", b"M105", b"M112", b"M105")


class Devices(bl.Board):
	devices = ()
	limits = dict(timeout=60000000)

	def trace_entries(self):
		# Skip the inner loops of the EEPROM and panel delays.
		for pc in self.code:
			self.u.hook_add(uc.UC_HOOK_BLOCK, self.visit, None, pc, pc)

	def start_spi(self):
		self.m.feed(DATA, (0xa55a, 0xffff, 0, 0, 0x93, 0x41))

	def ready_spi(self):
		require(("wake",) in self.m.events)

	@contextmanager
	def attach(self, resources, orientation, *, files=None, labels=None, icons=()):
		extra = {FLASH+0x25884: b"%d/%d\0", FLASH+0x2582c: b"%u\0"}
		extra.update(labels or {})
		descriptors = [(name, 32, 35) for name in HOME_SMALL]
		descriptors.extend((name, 78, 104) for name in HOME_KEYS)
		descriptors.extend(icons)
		directory = test_flash(extra, descriptors, orientation)
		directory.update({0: pack("<I", 0xaa558761), 0x600000: bytes(4)})
		directory.update(files or {})
		self.machines = (self.m,)
		self.chip = EEPROM(self.m, self.eeprom)
		with fsmc(self), lcd(self), resources.attach(self.m, original=self.original, extra=extra), \
				SerialFlash(self.m, directory).attach(), self.chip.attach():
			yield


def check_start(board, orientation, fresh):
	m, chip = board.m, board.chip
	require(not board.calls, "Unexpected driver substitution")
	require(m.read(PANEL, 2) == 0x9341 and m.read(PAGE, 1) == 1)
	bounds = (3836, 400, 3805, 212) if orientation == 0xee else (400, 3836, 212, 3805)
	require(m.cpu.mem_read(CAL, 16) == pack("<4I", *bounds))
	require(m.events.count(("wake",)) == 1 and sum(e[0] == "flash" for e in m.events) == 37)
	bands = [e for e in m.events if e[0] == "dma" and e[3] == 15360]
	require(bands == [("dma", 0x9000+i*15360, 0x200028b8, 15360) for i in range(10)])
	image_counts(m, 0, 3, 32*35)
	require(all(chip.access["read", address] for address in range(2048)))
	require(chip.access.total() == (4108 if fresh else 2048))
	if fresh:
		require(sum(n for (op, _), n in chip.access.items() if op == "write") == 1080)
		require(m.cpu.mem_read(STEPS, 12) == pack("<3f", 400, 400, 400))
	else:
		require(m.cpu.mem_read(STEPS, 12) == board.eeprom[3:15] == SAVED)


def check_change(board, line):
	live = board.u.mem_read(STEPS, 12)
	stored = board.eeprom[3:15]
	if line == CHANGE[0]:
		require(live == SAVED and stored != SAVED)
	elif line == CHANGE[1]:
		require(live == stored == SAVED and b"stored to EEPROM." in board.uart[-1])
	elif line == CHANGE[2]:
		require(live == pack("<3f", 90, 90, 90) and stored == SAVED)
	elif line == CHANGE[3]:
		require(live == stored == SAVED and b"loaded from EEPROM." in board.uart[-1])
	else:
		# The original also reinterprets the prior step counts at the new scale.
		require(b"X:44.92 Y:49.85 Z:9.923" in board.uart[-1])


def verify(sections, entries, raw=None, offsets=None, update=False):
	require(not update or raw is not None, "A stock comparison is required to record device results")
	resources = PanelResources(Machine(sections, {}), entries)
	rows = ["Start\tInput\tState and events (SHA-256)"]
	visits, interrupts = Counter(), Counter()
	image = bytes(2048)
	for stage, orientation, fill in (("blank", 0xee, 0x5a), ("restart", 0, 0xff)):
		candidate = Devices(sections, entries, image, True)
		boards = [candidate]
		if raw is not None:
			stock = {name: FLASH+off for name, off in offsets.items()}
			boards.insert(0, Devices(None, stock, image, True, raw))
		fresh = stage == "blank"
		with ExitStack() as devices:
			for board in boards:
				devices.enter_context(board.attach(resources, orientation))
				board.start(fill)
				check_start(board, orientation, fresh)
			bl.compare(boards, stage)
			rows.append(f"{stage}\treset\t{bl.fingerprint(boards[0])}")
			for i, line in enumerate(MOVE + (CHANGE if fresh else NOTIFY)):
				for board in boards:
					board.send(line+b"\n")
				bl.compare(boards, line)
				if i == len(MOVE)-1:
					require(b"X:41.00 Y:42.00 Z:6.000" in candidate.uart[-1])
				if fresh and i >= len(MOVE):
					check_change(candidate, line)
				rows.append(f"{stage}\t{line.decode()}\t{bl.fingerprint(boards[0])}")
			if not fresh:
				# This is a result under the four simulated service responses.
				# The application echoes M112 and retains both target values.
				require(candidate.visits["q5_m112_notify"] == 1)
				require(candidate.uart[-2] == b"M112\nok 0\r\nUnknown command:M112 \r\n")
				require(candidate.uart[-3] == candidate.uart[-1], candidate.uart[-3:])
				require(b"/185 B:" in candidate.uart[-1] and b" /55 B@:" in candidate.uart[-1])
				require(candidate.u.mem_read(0x20001360, 4) == pack("<f", 185))
				require(candidate.u.mem_read(0x200016d8, 4) == pack("<f", 55))
			require(boards[0].chip.access == candidate.chip.access)
			image = bytes(candidate.eeprom)
			visits.update(candidate.visits)
			interrupts.update(candidate.interrupts)
	if update:
		REFERENCE.write_text("\n".join(rows)+"\n", encoding="utf-8", newline="\n")
	else:
		saved = REFERENCE.read_text(encoding="utf-8").splitlines()
		require(rows == saved, "Device results changed", difference(saved, rows))
	return dict(starts=2, commands=len(rows)-3, interrupts=interrupts, visits=visits)
