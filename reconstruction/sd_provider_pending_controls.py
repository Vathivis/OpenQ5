"""Preserve M23, M24 and M25 effects while a checked recovery prompt is pending."""
from collections import Counter
from contextlib import ExitStack
from struct import pack, pack_into

import build
import unicorn as uc
from dispatch_m_test import NAME
from display_dispatch_test import FLAGS
from display_leveling import MENU, PAGE
from display_print_test import PRINT
from display_prompts import DIALOG
from machine import REGS, require
from recovery_service_test import fixture
from sd_blocks import LOCKS, VOLUME, VOLUMES
from sd_board_browser import scratch
from sd_board_complete import foreground
from sd_board_job import CURSOR, HISTORY, ControlPanel
from sd_board_mount import PFT
from sd_board_restore import CHAIN, DATA, JOB, RESTART, SAVED_AT
from sd_board_resume import FAN, prepare
from sd_board_select import CANCEL, OK
from sd_board_swap import LENGTH
from sd_command_service import CARD_COMMAND, SELECTED, request
from sd_files import FILE, POSITION, link
from sd_names import short_entry
from sd_position import ACTIVE, BED, HEATERS, MOUNTED, OFFSET, RECORD
from sd_provider_missing import ERROR
from sd_provider_restore_fault import Interrupted
from sd_reopen import STATUS

OTHER = b"1:/SECOND.GCO"
SERIAL_JOB = b"M106 S41\nM106 S45\nM106 S46\nM114\n"
SAVED = b"P:512|T0:200.00|B:65.00|FanSp:84|h:3|m:7|Z:1.00|F:25.00|C:0|"
CLOCK = pack("<H4B", 3, 7, 0, 0, 0)
WRITTEN = b"P:0|T0:0.00|B:0.00|FanSp:0|h:0|m:0|Z:1.00|F:50.00|C:0|"
PLAYING = bytes(5)+b"\1"
M23, M24, M25 = b"M23 SECOND.GCO\n", b"M24\n", b"M25\n"
CASES = ((M23, M24), (M24,), (M25,))
FATS = (1000, 5000, 90000)


def media(k, pending=True):
	v, _, restart = prepare(k, 2, 2048)
	require(restart == RESTART)
	if pending:
		image, disk = fixture(v)
		disk[v.data+2*v.size] = SAVED.ljust(512, b"\0")
	else:
		image, disk = bytearray(2048), dict(v.blocks)
	root = bytearray(disk[v.root])
	pack_into("<I", root, 64+28, len(DATA))
	root[96:128] = short_entry(b"SECOND  GCO", 9, len(SERIAL_JOB))
	disk[v.root] = bytes(root)
	fat = bytearray(disk[v.first])
	link(fat, v.fat, 9, 0xfffffff)
	disk[v.first] = disk[v.first+v.width] = bytes(fat)
	for i, cluster in enumerate(CHAIN):
		for n in range(v.size):
			at = 512*(v.size*i+n)
			disk[v.data+v.size*(cluster-2)+n] = DATA[at:at+512].ljust(512, b"\0")
	disk[v.data+7*v.size] = SERIAL_JOB.ljust(512, b"\0")
	return v, image, disk


class Pending(Interrupted):
	def connect(self, *args):
		self.commands = []
		super().connect(*args)

	def stop(self, u, pc, width, stage):
		if u.reg_read(REGS[0]) == CARD_COMMAND:
			self.commands.append(request(self.m))
			return
		return super().stop(u, pc, width, stage)

	def observe_targets(self):
		self.targets = []
		for field in (self.m.read(HEATERS)+12, BED+12, 0x2000a26c):
			self.u.hook_add(uc.UC_HOOK_MEM_WRITE, self.store, field, field-3, field+3)

	def store(self, u, kind, address, width, value, field):
		lo = max(address, field)
		hi = min(address+width, field+4)
		if lo < hi:
			part = (value >> (8*(lo-address))) & ((1 << (8*(hi-lo)))-1)
			if part:
				self.targets.append((field, part << (8*(lo-field))))


def boot(stack, sections, entries, panel, v, image, disk):
	b = Pending(sections, entries, bytearray(image), False)
	b.connect(stack, panel, v, dict(disk), False)
	b.start(0x55)
	b.check()
	b.observe_targets()
	return b


def checked(archive, owners, *, hold):
	sections, entries, imports = build.link_test(archive, owners, application=True, provider=build.SERVICE_MAIN,
		confirm_recovery=True, check_recovery=True, hold_recovery=hold)
	require(not imports and entries.keys() == owners.keys())
	return sections, entries


def clock(b):
	return bytes(b.u.mem_read(PRINT, 6))


def timer_calls(b):
	return tuple(b.visits["q5_print_time_"+op] for op in ("reset", "start", "stop"))


def retained(b):
	return bytes(b.eeprom), bytes(b.u.mem_read(RECORD, 73))


def cold(b):
	m = b.m
	require(not b.targets and not m.read(m.read(HEATERS)+12) and not m.read(BED+12))
	require(not m.read(0x2000a26c))


def state(b, page, status, active, timer, mounted=1):
	m = b.m
	require(m.read(PAGE, 1) == page and m.read(STATUS, 1) == status)
	require(m.read(FILE+ACTIVE, 1) == active and m.read(FILE+MOUNTED, 1) == mounted)
	require(not m.read(FLAGS, 1) and clock(b) == timer)
	b.check()


def prompt(b, disk, mounted=1):
	m = b.m
	state(b, 21, 0, 0, CLOCK, mounted)
	require(m.read(DIALOG, 1) == 2 and m.read(MENU, 2) == 0x1501 and m.read(MENU+50, 1) == 1)
	require(m.string(SELECTED) == JOB and not m.string(NAME) and m.read(CURSOR) == HISTORY)
	require(not m.read(FILE) and not m.read(LOCKS) and not m.read(FILE+OFFSET) and not m.read(LENGTH))
	require(m.read(VOLUMES+4) == (VOLUME if mounted else 0))
	require(m.read(RECORD, 1) == b.eeprom[0x44c] == 0xa8 and m.read(RECORD+0x24) == SAVED_AT)
	require(m.string(RECORD+0x28) == JOB and b.disk.blocks == disk)
	require(not m.read(FAN, 1) and not b.played and not b.answers and not b.seeks)
	require(not b.visits["q5_resume_position"] and not b.visits["q5_resume_print"])
	cold(b)
	window = m.read(DIALOG+4, 2)
	with scratch([b]):
		require(window and b.call("window_valid", [window]) == 1)
		for point, slot in ((OK, 12), (CANCEL, 14)):
			require(b.call("window_at", point) == m.read(DIALOG+slot, 2) != 0)
	return window


def other(b, position):
	m = b.m
	require(m.string(SELECTED) == OTHER and m.read(FILE) == m.read(LOCKS) == VOLUME)
	require(m.read(LOCKS+10, 2) == 1 and m.read(FILE+12) == m.read(LENGTH) == len(SERIAL_JOB))
	require(m.read(FILE+OFFSET) == m.read(POSITION) == position)
	cold(b)


def serial(b, cmd, reply=b""):
	n = b.visits["q5_dispatch_m"]
	b.send(cmd)
	require(b.uart[-1] == cmd+b"ok 0\r\n"+reply, cmd, b.uart[-1])
	require(b.visits["q5_dispatch_m"] == n+1)


def select(b):
	serial(b, M23, b" Size:32\r\nFile selected\r\n")
	require(b.commands[-1] == (23, OTHER) and b.opens[-1] == (OTHER, 1) and b.m.string(NAME) == OTHER)
	other(b, 0)


def ordinary(sections, entries, panel, k):
	# A fresh board with both jobs but no recovery record must still
	# accept the four serial commands. M32 is used only without a prompt.
	v, image, disk = media(k, False)
	with ExitStack() as stack:
		b = boot(stack, sections, entries, panel, v, image, disk)
		m = b.m
		state(b, 1, 0, 0, bytes(6))
		require(not m.read(DIALOG, 1) and not m.read(FILE) and not m.read(LOCKS))
		select(b)
		state(b, 1, 0, 0, bytes(6))
		serial(b, M24)
		state(b, 3, 1, 1, PLAYING)
		foreground([b], "first secondary command")
		other(b, 9)
		require(m.read(FAN, 1) == 41)
		serial(b, M25)
		state(b, 6, 2, 0, bytes(6))
		foreground([b], "pause")
		other(b, 9)
		require(not b.uart[-1] and m.read(FAN, 1) == 41)
		serial(b, M24)
		state(b, 3, 1, 1, PLAYING)
		foreground([b], "resume")
		other(b, 18)
		require(m.read(FAN, 1) == 45 and timer_calls(b) == (1, 2, 1))
		serial(b, b"M22\n")
		require(not m.read(VOLUMES+4) and not m.read(LOCKS) and not m.read(FILE))
		serial(b, b"M21\n")
		serial(b, b"M32 SECOND.GCO\n")
		state(b, 3, 1, 1, PLAYING)
		other(b, 0)
		foreground([b], "first command again")
		other(b, 9)
		require(m.read(FAN, 1) == 41)
		serial(b, b"M22\n")
		require(b.commands == [(23, OTHER), (24, None), (25, None), (24, None),
			(22, None), (21, None), (32, OTHER[3:]), (22, None)])
		require(b.played == [(b"M106 S41", 9, 9), (b"M106 S45", 18, 18), (b"M106 S41", 9, 9)])
		require(not m.read(FILE) and not m.read(LOCKS) and b.disk.blocks == disk)
		b.check()
		return dict(boots=1, ordinary=1, control_commands=len(b.commands), control_lines=len(b.played),
			sdio=len(b.served))


def unguarded(sections, entries, panel, k, sequence):
	v, image, disk = media(k)
	with ExitStack() as stack:
		b = boot(stack, sections, entries, panel, v, image, disk)
		m = b.m
		prompt(b, disk)
		before = retained(b)
		count = len(b.opens)
		first = len(b.disk.transfers)
		require(not b.commands and timer_calls(b) == (0, 0, 0))
		started = sequence[0] == M23
		if started:
			select(b)
			state(b, 21, 0, 0, CLOCK)
			require(b.commands == [(23, OTHER)] and retained(b) == before and not b.played)
			require(m.read(DIALOG, 1) == 2 and b.disk.blocks == disk and not m.read(FAN, 1))
			serial(b, M24)
			state(b, 3, 1, 1, PLAYING)
			require(timer_calls(b) == (1, 1, 0) and b.commands == [(23, OTHER), (24, None)])
			other(b, 0)
		elif sequence == (M24,):
			serial(b, M24, ERROR)
			state(b, 21, 0, 0, bytes(6), 0)
			require(timer_calls(b) == (1, 0, 0) and b.commands == [(24, None)])
		else:
			require(sequence == (M25,))
			serial(b, M25)
			state(b, 6, 0, 0, CLOCK)
			require(timer_calls(b) == (0, 0, 1) and b.commands == [(25, None)])
		require(retained(b) == before and b.disk.blocks == disk and not b.played)
		require(not m.read(FAN, 1) and not b.seeks and not b.answers)
		require(m.read(DIALOG, 1) == 2 and m.read(VOLUMES+4) == VOLUME)
		foreground([b], "one pass without a touch")
		if started:
			state(b, 3, 1, 1, PLAYING)
			other(b, 9)
			require(b.played == [(b"M106 S41", 9, 9)] and m.read(FAN, 1) == 41)
			require(b.opens[count:] == [(OTHER, 1), (PFT, 18)])
			sector = v.data+2*v.size
			expected = dict(disk)
			expected[sector] = WRITTEN.ljust(512, b"\0")
			require(b.disk.blocks == expected)
			require([n for w, n, _, _ in b.disk.transfers[first:] if w] == [sector, v.root])
		else:
			require(not b.uart[-1] and not b.played and not m.read(FAN, 1))
			require(m.string(SELECTED) == JOB and not m.string(NAME))
			require(not m.read(FILE) and not m.read(LOCKS) and not m.read(LENGTH))
			require(len(b.opens) == count and b.disk.blocks == disk and not b.disk.transfers[first:])
			if sequence == (M24,):
				state(b, 21, 0, 0, bytes(6), 0)
			else:
				state(b, 6, 0, 0, CLOCK)
		require(retained(b) == before and not b.seeks and not b.answers)
		cold(b)
		b.check()
		return dict(boots=1, prompts=1, commands=len(sequence), started_other=int(started),
			timer_reset=int(sequence[-1] == M24), cleared_mount=int(sequence == (M24,)),
			screen_six=int(sequence == (M25,)), sdio=len(b.served))


def exercise(sections, entries):
	total = Counter()
	panel = ControlPanel(sections, entries)
	for k in FATS:
		for sequence in CASES:
			total.update(unguarded(sections, entries, panel, k, sequence))
		total.update(ordinary(sections, entries, panel, k))
	return dict(total)


def verify(archive, owners):
	return exercise(*checked(archive, owners, hold=False))
