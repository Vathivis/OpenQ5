"""Refuse serial M32 before selection while recovery dialog 2 is pending."""
from contextlib import ExitStack

from display_leveling import PAGE
from display_print_test import PRINT
from display_recovery_choice import PROBES, check_targets
from display_recovery_eof_choice import CLOCK, COLD, FATS, HOT, prompt, quiet, touch
from display_recovery_guard_checked import live_home, paused
from display_serial_recovery_overlap import DATA, ORIGINAL, OTHER, SERIAL, SETUP, media, start
from machine import require
from sd_blocks import LOCKS, VOLUME
from sd_board_complete import foreground
from sd_board_job import ControlPanel
from sd_board_resume import FAN, JOB, MOVE
from sd_board_select import CANCEL, OK
from sd_command_service import SELECTED
from sd_files import FILE, POSITION, link
from sd_position import ACTIVE, BED, HEATERS, OFFSET, RECORD, floating
from sd_reopen import STATUS
from thermal_board_test import ROOM, ThermalBoard, h, pwm


REFUSED = SERIAL+b"ok 0\r\nError:SD request failed\r\n"
COMPETING = b"".join(command for command, _ in SETUP)+DATA


def snapshot(b):
	m = b.m
	return (bytes(b.eeprom), bytes(b.u.mem_read(FILE, 0x228)), bytes(b.u.mem_read(FILE+0x45c, 19)),
		bytes(b.u.mem_read(LOCKS, 24)), bytes(b.u.mem_read(SELECTED, 100)), bytes(b.u.mem_read(PRINT, 6)),
		m.read(STATUS, 1), m.read(FAN, 1), m.read(RECORD, 1), tuple(b.disk.transfers))


def pending(b):
	m = b.m
	window = prompt(b)
	initial = snapshot(b)
	b.send(SERIAL)
	require(b.uart[-1] == REFUSED, b.uart[-1])
	for phase in range(4):
		if phase:
			ThermalBoard.elapsed(b, ROOM, ROOM)
			require(not b.uart[-1])
		require(not quiet(m) and not b.trace)
		require(snapshot(b) == initial and b.disk.blocks == b.volume.blocks)
		require(not b.requests and not b.answers and b.opens == PROBES and not b.seeks)
		require(not m.read(FILE) and not m.read(FILE+ACTIVE, 1) and not m.read(STATUS, 1))
		require(not m.read(LOCKS) and not m.read(FAN, 1) and not m.read(POSITION))
		require(not m.read(h.DUTY, 2) and not m.read(pwm.LATCH, 2))
		require(not b.visits["q5_print_time_start"] and b.visits["q5_dispatch_command"] == 1)
		check_targets(b, (0, 0))
	require(prompt(b) == window)


def answer(b, action):
	m = b.m
	before = bytes(b.eeprom)
	touch(b, action)
	require(not b.uart[-1] and not b.requests and not m.read(FAN, 1))
	if action == OK:
		require(b.answers == [JOB] and b.opens == PROBES+[(JOB, 1)])
		require(b.seeks == [(0, 0, 0, 0, 0), (5, 5+len(MOVE), 5, 0, 1)])
		require(m.read(FILE+12) == len(ORIGINAL) and m.read(FILE+16) == 5)
		require(m.read(LOCKS+8, 2) == 2)
		last = b.trace.index(("return", "resume_print", 0, 0))
		require(not any(e[0] == "heat" for e in b.trace[:last]))
		require(b.trace[last+1:] == [("heat", "bed", floating(65)), ("heat", "tool", floating(200)),
			("heat", "display", floating(200))])
	else:
		require(not b.answers and not b.seeks and b.opens == PROBES)
		require(("return", "fat_unlink", 0, 0) in b.trace and not b.visits["q5_resume_position"])
		live_home(b)
	for phase in range(4):
		if phase:
			ThermalBoard.elapsed(b, ROOM, ROOM)
		if action == OK:
			paused(b)
			check_targets(b, (200, 65))
		else:
			require(m.read(PAGE, 1) == 1 and not m.read(STATUS, 1) and not m.read(FILE))
			require(not quiet(m) and not any(e[0] == "heat" for e in b.trace))
			check_targets(b, (0, 0))
		require(m.read(h.DUTY, 2) == (0xffff if phase and action == OK else 0))
		require(m.read(pwm.LATCH, 2) == (0xffff if phase >= 2 and action == OK else 0))
		require(not m.read(FAN, 1) and m.cpu.mem_read(PRINT, 6) == CLOCK)
	b.send(b"M105\n")
	require(b.uart[-1] == (HOT if action == OK else COLD))
	require(b.visits["q5_dispatch_command"] == b.visits["q5_dispatch_m"] == 2)
	require(not b.requests and not quiet(m))
	check_card(b, before, action)
	b.check()


def check_card(b, before, action):
	vol, disk = b.volume, b.disk.blocks
	if action == OK:
		require(b.eeprom == before and disk == vol.blocks and not any(op[0] for op in b.disk.transfers))
		return
	require(b.eeprom == before[:0x44c]+b"\xa9"+before[0x44d:])
	writes = [vol.root, vol.first, vol.first+vol.width]+([vol.base+1] if vol.fat == 3 else [])
	require([n for write, n, _, _ in b.disk.transfers if write] == writes)
	require({n for n, data in disk.items() if vol.blocks.get(n) != data} == set(writes))
	root = bytearray(vol.blocks[vol.root])
	root[32] = 0xe5
	fat = bytearray(vol.blocks[vol.first])
	link(fat, vol.fat, 4, 0)
	require(disk[vol.root] == root and disk[vol.first] == disk[vol.first+vol.width] == fat)


def home_control(b, image, disk):
	# A fresh serial start at home must still reach the service. Put both
	# temperature commands in the file to detect any premature dispatch.
	m = b.m
	live_home(b)
	require(b.eeprom == image and not m.read(PRINT, 6) and not m.read(FAN, 1))
	require(m.string(SELECTED) == b"notValid" and not b.visits["q5_resume_reopen"])
	check_targets(b, (0, 0))
	b.send(SERIAL)
	require(b.uart[-1] == SERIAL+b"ok 0\r\n" and b.requests == [(32, b"SECOND.GCO")])
	require(b.opens == PROBES+[(OTHER, 1)] and m.string(SELECTED) == OTHER)
	require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.read(LOCKS+8, 2) == 3)
	require(m.read(FILE+16) == 6 and m.read(FILE+12) == len(COMPETING))
	require(not m.read(POSITION) and not m.read(FILE+OFFSET))
	offset = 0
	for i, (line, reply) in enumerate(SETUP):
		foreground([b], ("competing job at home", i))
		offset += len(line)
		require(b.uart[-1] == reply and m.read(POSITION) == m.read(FILE+OFFSET) == offset)
		require(m.read(FILE+ACTIVE, 1) == m.read(STATUS, 1) == m.read(PRINT+5, 1) == 1)
		require(m.read(m.read(HEATERS)+12) == floating(165))
		require(m.read(BED+12) == floating(45 if i else 0))
		require(m.read(FAN, 1) == (33 if i == 2 else 0))
	require(b.disk.blocks == disk and not b.answers and not b.seeks)
	require(b.visits["q5_dispatch_m"] == 4)
	b.check()


def trial(sections, entries, panel, clusters, accept):
	image, vol = media(clusters, COMPETING)
	disk = vol.blocks
	for index, action in enumerate((OK, CANCEL) if accept else (CANCEL,)):
		with ExitStack() as stack:
			b = start(stack, sections, entries, panel, image, vol, disk)
			if index:
				require(b.eeprom == image)
			pending(b)
			answer(b, action)
			image, disk = bytes(b.eeprom), dict(b.disk.blocks)
	with ExitStack() as stack:
		b = start(stack, sections, entries, panel, image, vol, disk)
		home_control(b, image, disk)


def verify(sections, entries):
	panel = ControlPanel(sections, entries)
	for clusters in FATS:
		for accept in (False, True):
			trial(sections, entries, panel, clusters, accept)
	return dict(refused_m32=9, confirmed_original=3, cold_cancels=6, home_starts=6,
		accepted_m32=6, control_lines=18, sensor_passes=54)
