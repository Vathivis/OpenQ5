"""Preserve an M32 that starts a different job during recovery confirmation."""
from contextlib import ExitStack
from struct import pack

from display_busy_selection_provider import file_id
from display_leveling import MENU, PAGE
from display_print_test import PRINT
from display_prompts import DIALOG
from display_recovery_choice import PROBES, check_targets
from display_recovery_eof_choice import FATS, ScanBoard, medium, prompt
from display_selection_provider import second
from machine import REGS, require
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import press, scratch
from sd_board_complete import foreground
from sd_board_job import ControlPanel
from sd_board_mount import PFT
from sd_board_resume import FAN, JOB, MOVE
from sd_board_select import CANCEL, OK
from sd_command_service import CARD_COMMAND, SELECTED, request
from sd_files import FILE, POSITION, link
from sd_names import short_entry
from sd_position import ACTIVE, BED, HEATERS, MOUNTED, OFFSET, RECORD, floating
from sd_reopen import STATUS


OTHER = b"1:/SECOND.GCO"
SERIAL = b"M32 SECOND.GCO\n"
ORIGINAL = b"M114\n"+MOVE+b"M105\n"
LINES = tuple(b"M106 S%d\n" % value for value in range(41, 81))
DATA = b"".join(LINES)
CHANGED = b"P:0|T0:165.00|B:45.00|FanSp:33|h:0|m:0|Z:0.50|F:50.00|C:0|"
SETUP = ((b"M104 S165\n", b"TargetExtr0:165\r\n"), (b"M140 S45\n", b"TargetBed:45\r\n"),
	(b"M106 S33\n", b"Fanspeed:33\r\n"))


class CompetingJob(ScanBoard):
	def connect(self, *args):
		super().connect(*args)
		self.requests = []

	def stop(self, u, pc, width, stage):
		if u.reg_read(REGS[0]) == CARD_COMMAND:
			# Observe the request at the C provider without writing a reply.
			self.requests.append(request(self.m))
			return
		super().stop(u, pc, width, stage)


def media(clusters, data=DATA):
	image, vol = medium(clusters, ORIGINAL)
	root = bytearray(vol.blocks[vol.root])
	root[96:128] = short_entry(b"SECOND  GCO", 6, len(data))
	vol.blocks[vol.root] = bytes(root)
	fat = bytearray(vol.blocks[vol.first])
	link(fat, vol.fat, 6, 0xfffffff)
	vol.blocks[vol.first] = vol.blocks[vol.first+vol.width] = bytes(fat)
	require(len(data) <= 512)
	vol.blocks[vol.data+4] = data.ljust(512, b"\0")
	return image, vol


def start(stack, sections, entries, panel, image, vol, disk):
	b = CompetingJob(sections, entries, bytearray(image), False)
	b.connect(stack, panel, vol, dict(disk), False)
	b.start(0x55)
	b.check()
	require(b.opens == PROBES and not b.requests and not b.answers and not b.seeks)
	require(not b.m.read(FILE) and not b.m.read(LOCKS) and not b.m.read(STATUS, 1))
	require(not b.m.read(FILE+ACTIVE, 1) and not b.m.read(PRINT+5, 1))
	require(b.eeprom[0x474:0x494] == JOB.ljust(32, b"\0"))
	require(b.disk.blocks == disk and not any(op[0] for op in b.disk.transfers))
	b.observe()
	return b


def page(b, pending):
	m = b.m
	require(m.read(PAGE, 1) == (21 if pending else 1))
	require(m.read(MENU, 1) == 1 and m.read(MENU+50, 1) == int(pending))
	window = m.read(DIALOG+4 if pending else 0x2000c9c8, 2)
	with scratch([b]):
		require(window and b.call("window_valid", [window]) == 1)
		if pending:
			require(m.read(DIALOG, 1) == 2 and m.read(MENU+1, 1) == 21)
			for point, slot in ((OK, 12), (CANCEL, 14)):
				require(b.call("window_at", point) == m.read(DIALOG+slot, 2) != 0)


def running(b, identity, count, elapsed, action=None):
	m = b.m
	require(b.requests == [(32, b"SECOND.GCO")] and m.string(SELECTED) == OTHER)
	require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.read(LOCKS+8, 2) == 3)
	require(m.read(LOCKS+10, 2) == 1 and not m.read(LOCKS+12) and file_id(m) == identity)
	require(m.read(FILE+12) == len(DATA) and m.read(FILE+16) == 6 and m.read(FILE+MOUNTED, 1))
	require(m.read(FILE+ACTIVE, 1) == m.read(STATUS, 1) == 1)
	require(m.read(POSITION) == m.read(FILE+OFFSET) == sum(map(len, LINES[:count])))
	require(m.cpu.mem_read(PRINT, 6) == pack("<H4B", 0, 0, elapsed, 0, 1))
	require(m.read(FAN, 1) == (40+count if count else 33))
	require(m.read(m.read(HEATERS)+12) == floating(165) and m.read(BED+12) == floating(45))
	require(m.read(0x2000a26c) == floating(165 if action == CANCEL else 0))
	require(b.answers == ([OTHER] if action == OK else []) and not b.seeks)
	require(not b.visits["q5_resume_position"] and not b.visits["q5_resume_print"])
	require(b.visits["q5_dialog_screen"] == 1+int(action == OK))
	require(b.visits["q5_menu_01"] == int(action == CANCEL))
	require(b.opens == PROBES+[(OTHER, 1)]+([(PFT, 18)] if count else []))
	if count:
		require(b.uart[-1] == b"Fanspeed:%d\r\n" % (40+count))
	page(b, action != CANCEL)
	b.check()


def retained(b, before, cancelled):
	disk, vol = b.disk.blocks, b.volume
	sector = vol.data+2
	root = bytearray(vol.blocks[vol.root])
	fat = bytearray(vol.blocks[vol.first])
	writes = [sector, vol.root]
	changed = {sector}
	if cancelled:
		root[32] = 0xe5
		link(fat, vol.fat, 4, 0)
		writes += [vol.root, vol.first, vol.first+vol.width]+([vol.base+1] if vol.fat == 3 else [])
		changed.update(writes)
	require([n for write, n, _, _ in b.disk.transfers if write] == writes)
	require({n for n, data in disk.items() if vol.blocks.get(n) != data} == changed)
	require(disk[sector] == CHANGED.ljust(512, b"\0"))
	require(disk[vol.root] == root and disk[vol.first] == disk[vol.first+vol.width] == fat)
	require(b.eeprom == (before[:0x44c]+b"\xa9"+before[0x44d:] if cancelled else before))
	require(b.m.read(RECORD, 1) == b.eeprom[0x44c] == (0xa9 if cancelled else 0xa8))
	require(b.eeprom[0x474:0x494] == JOB.ljust(32, b"\0"))
	require(b.visits["q5_fat_unlink"] == int(cancelled))


def confirm_mixed(b, image, checked):
	# Boot reads the six changed settings from the new on-card record.
	# The path remains the original name in EEPROM.
	m = b.m
	expected = bytearray(image)
	for at, value in ((0x469, 50), (0x46b, 45), (0x46c, 165), (0x494, 33), (0x496, 0), (0x49a, 0)):
		expected[at] = value
	require(b.eeprom == expected and m.string(SELECTED) == JOB)
	require(m.read(RECORD, 1) == 0xa8 and not b.trace)
	page(b, True)
	press([b], OK, 6)
	require(b.answers == [JOB] and b.opens == PROBES+[(JOB, 1)])
	require(b.seeks == [(0, 0, 0, 0, 0), (5, 5+len(MOVE), 5, 0, 1)])
	require(m.read(MENU, 2) == 0x0603 and m.read(MENU+50, 1) == 1)
	require(m.read(STATUS, 1) == 4 and not m.read(FILE+ACTIVE, 1))
	require(m.string(SELECTED) == JOB and m.read(FILE) == m.read(LOCKS) == VOLUME)
	require(m.read(FILE+12) == len(ORIGINAL) and m.read(FILE+16) == 5)
	require(m.read(LOCKS+8, 2) == 2 and m.read(LOCKS+10, 2) == 1 and not m.read(LOCKS+12))
	require(m.read(POSITION) == m.read(FILE+OFFSET) == 5 and not m.read(PRINT, 6))
	require(m.read(FAN, 1) == 33 and b.eeprom == expected)
	check_targets(b, (165, 45))
	first = b.trace.index(("call", "file_seek"))
	last = b.trace.index(("return", "resume_print", 0, 0))
	for field, target in (("bed", 45), ("tool", 165), ("display", 165)):
		index = b.trace.index(("heat", field, floating(target)))
		require(index > last if checked else index < first)


def trial(sections, entries, panel, clusters, action, checked):
	image, vol = media(clusters)
	with ExitStack() as stack:
		b = start(stack, sections, entries, panel, image, vol, vol.blocks)
		prompt(b)
		before = bytes(b.eeprom)
		for cmd, reply in SETUP:
			b.send(cmd)
			require(b.uart[-1] == cmd+b"ok 0\r\n"+reply)
		b.send(SERIAL)
		require(b.uart[-1] == SERIAL+b"ok 0\r\n")
		identity = file_id(b.m)
		running(b, identity, 0, 0)
		require(b.eeprom == before and b.disk.blocks == vol.blocks)
		second(b)
		foreground([b], "first command from SECOND.GCO")
		running(b, identity, 1, 1)
		retained(b, before, False)
		press([b], action, 21 if action == OK else 1)
		running(b, identity, 5, 1, action)
		retained(b, before, action == CANCEL)
		second(b)
		foreground([b], "next command from SECOND.GCO")
		running(b, identity, 6, 2, action)
		retained(b, before, action == CANCEL)
		require(b.uart[-6:] == [b"Fanspeed:%d\r\n" % v for v in range(41, 47)])
		image, disk = bytes(b.eeprom), dict(b.disk.blocks)
	with ExitStack() as stack:
		b = start(stack, sections, entries, panel, image, vol, disk)
		m = b.m
		require(not m.read(PRINT, 6) and not m.read(FAN, 1))
		check_targets(b, (0, 0))
		if action == OK:
			confirm_mixed(b, image, checked)
		else:
			page(b, False)
			require(m.string(SELECTED) == b"notValid" and b.eeprom == image)
			require(m.read(RECORD, 1) == 0xa9 and not b.visits["q5_resume_reopen"])
		require(b.disk.blocks == disk and not any(op[0] for op in b.disk.transfers))
		b.check()


def verify(sections, entries, *, check_recovery):
	panel = ControlPanel(sections, entries)
	for clusters in FATS:
		for action in (OK, CANCEL):
			trial(sections, entries, panel, clusters, action, check_recovery)
	return dict(accepted_m32=6, retained_job_lines=36, refused_ok=3, cancels=3, mixed_restarts=3,
		home_restarts=3, check_recovery=check_recovery)
