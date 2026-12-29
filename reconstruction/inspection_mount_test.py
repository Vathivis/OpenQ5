"""Change only the simulated medium between the profile close and the print mount."""
from functools import partial

import inspection_panel_test as panel
from board_link import PRINT_SETUP
from cold_start import PROFILE, profile_volume, report
from display_leveling import PAGE
from machine import REGS, require
from sd_blocks import LOCKS, VOLUME, VOLUMES
from sd_browser_page import NAMES, ROWS, STATE
from sd_card import ARG, STATUS
from sd_command_service import SELECTED
from sd_files import FILE
from sd_position import MOUNTED
from sd_power import TIMEOUT
from thermal_board_test import ROOM, ThermalBoard

FRESH = b"1:/FRESH.GCO"


class ChangeCard(panel.PanelBoard):
	def __init__(self, *args, medium, absent):
		super().__init__(*args)
		self.medium, self.absent = medium, absent
		self.boundary = None
		self.timeouts = 0

	def stop(self, u, pc, width, stage):
		if u.reg_read(REGS[0]) == PRINT_SETUP:
			require(self.boundary is None and len(self.opens) == self.visits["q5_file_close"] == 1)
			require(not self.m.read(FILE) and not self.m.read(LOCKS) and not self.m.read(LOCKS+12))
			require(not self.pending and not self.suspended and not any(self.replies.values()))
			self.boundary = len(self.disk.transfers)
			self.volume = self.medium
			self.disk.blocks = dict(self.medium.blocks)
		super().stop(u, pc, width, stage)

	def answer(self, port):
		# Allow identification. Fail the first block command without
		# supplying a sector, a DMA transfer or an interrupt.
		if self.boundary is not None and self.absent and port == STATUS and not self.replies[port]:
			require(self.disk.index() == 16 and self.disk.reg(ARG) == 512)
			self.card.commands.append((16, 512))
			self.timeouts += 1
			return TIMEOUT
		return super().answer(port)


def verify(sections, entries):
	for clusters, fill in panel.CARDS:
		original, _ = profile_volume(sections, entries, clusters, PROFILE, job=(panel.JOB, b"M115\n"))
		replacement, _ = profile_volume(sections, entries, clusters, PROFILE, job=(FRESH, b"M114\n"))
		invalid, _ = profile_volume(sections, entries, clusters, PROFILE)
		invalid.blocks[0] = bytes(512)
		for mode, medium in (("same", original), ("changed", replacement), ("invalid", invalid), ("timeout", original)):
			board = partial(ChangeCard, medium=medium, absent=mode == "timeout")
			with panel.power(sections, entries, clusters, fill, None, volume=original, board=board) as b:
				m = b.m
				require(b.starts == [0, 0, b.boundary] and b.boundary > 0)
				transfers = b.disk.transfers[b.boundary:]
				require(b.timeouts == int(mode == "timeout"))
				if mode in ("invalid", "timeout"):
					require(transfers == ([(False, 0, 1, False)] if mode == "invalid" else []))
					require(m.read(STATE, 1) == 3 and not m.read(FILE+MOUNTED, 1))
					require(not m.read(VOLUME, 1) and not m.read(VOLUMES+4))
					require(not m.read(ROWS, 1) and not m.string(SELECTED) and not m.string(NAMES))
					require(m.string(m.read(panel.FATAL)) == b"SD startup mount failed")
					require(b.uart[0].endswith(b"Error:SD startup mount failed\r\n"))
					b.text(10, 210, b"SD ERROR - RESET")
					opens, reads = list(b.opens), len(b.served)
					b.touch(panel.FILES, 1)
					b.send(b"M32 PRINT.GCO\n")
					require(b.uart[-1] == b"M32 PRINT.GCO\n"+panel.LOCKED)
					report(b, b"M105\n", b"T:0.00 /0 B:0.00 /0 B@:0 @:0\r\n")
					ThermalBoard.elapsed(b, ROOM, ROOM)
					report(b, b"M105\n", panel.TEMPERATURE)
					b.update()
					b.text(10, 210, b"SD ERROR - RESET")
					require(b.opens == opens and not b.scans and len(b.served) == reads)
					require(b.timeouts == int(mode == "timeout"))
					continue
				require(transfers == [(False, n, 1, False) for n in medium.mount_reads()])
				require(m.read(FILE+MOUNTED, 1) and m.read(VOLUMES+4) == VOLUME)
				require(m.read(VOLUME, 1) == medium.fat and m.read(VOLUME+6, 2) == 2)
				require(not m.read(panel.FATAL))
				panel.prompt(b, FRESH if mode == "changed" else panel.JOB)
				if mode == "changed":
					# Reading M114 here alone would not detect a stale entry.
					# The new name, confirmation, open call and data must agree.
					panel.accept(b, FRESH)
					panel.complete(b, b"M114\n")
					require((panel.JOB, 1) not in b.opens)
				else:
					b.touch(panel.CANCEL, 2)
				require(m.read(PAGE, 1) == (1 if mode == "changed" else 2))
	return dict(boots=12, unchanged=3, exchanged=3, timeouts=3, bad_signatures=3)
