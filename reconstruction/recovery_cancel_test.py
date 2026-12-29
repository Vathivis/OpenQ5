"""Cancel after release. Preserve the prompt until a card can be updated."""
from contextlib import ExitStack

from display_recovery_action_combined import MOUNT, boot, cold, item, release
from display_recovery_eof_choice import CANCEL, FATS, ROOM, ThermalBoard, medium, prompt, quiet, touch
from display_recovery_guard_checked import USABLE, live_home
from display_serial_recovery_held import check_card
from machine import require
from sd_board_job import ControlPanel


def exercise(sections, entries, panel, clusters):
	image, vol = medium(clusters, USABLE)
	with ExitStack() as stack:
		b = boot(stack, sections, entries, panel, image, vol, vol.blocks)
		window = prompt(b)
		before = bytes(b.eeprom)
		release(b, False)
		transfers = list(b.disk.transfers)
		touch(b, CANCEL)
		require(b.uart[-1] == b"Error:SD recovery cleanup failed\r\n")
		require(prompt(b) == window and not b.trace and not b.answers and not b.seeks)
		require(b.eeprom == before and b.disk.transfers == transfers and b.disk.blocks == vol.blocks)
		cold(b, False)
		item(b, MOUNT)
		# Give the released touch one normal sampling interval before
		# pressing the same button on the same live window again.
		ThermalBoard.elapsed(b, ROOM, ROOM)
		cold(b, True)
		require(prompt(b) == window and not b.uart[-1] and b.eeprom == before)
		require(not b.trace and not any(op[0] for op in b.disk.transfers))
		touch(b, CANCEL)
		require(not b.uart[-1] and not b.answers and not b.seeks)
		require(all(op[1] == "sd_write_blocks" for op in b.trace))
		check_card(b, before, CANCEL)
		live_home(b)
		cold(b, True)
		image, disk = bytes(b.eeprom), dict(b.disk.blocks)
	with ExitStack() as stack:
		b = boot(stack, sections, entries, panel, image, vol, disk)
		live_home(b)
		cold(b, True)
		require(b.eeprom == image and not quiet(b.m) and not any(op[0] for op in b.disk.transfers))


def verify(sections, entries):
	panel = ControlPanel(sections, entries)
	for clusters in FATS:
		exercise(sections, entries, panel, clusters)
	return dict(refused=3, remounted=3, removed=3, home_restarts=3)
