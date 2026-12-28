"""Separate a fresh confirmation failure from Cancel and a busy service refusal."""
from contextlib import ExitStack
from struct import pack

from elftools.elf.elffile import ELFFile
from unicorn import arm_const as arm

import build
from display_action_provider import MOUNT, REMOVE, action, mounted
from display_dialog_provider import DialogCard, idle
from display_leveling import MENU, PAGE
from display_print_test import PRINT
from display_prompts import DIALOG
from machine import EXIT, REGS, require
from provider_test import REPLACEMENT
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import DIR, ROOT, SOURCE, STACK, press, scratch
from sd_board_complete import foreground
from sd_board_empty import EmptyBoard, empty_touch
from sd_board_job import ControlPanel, OPTIONS
from sd_board_resume import JOB
from sd_board_root import notice_font
from sd_board_select import CANCEL, OK, choose
from sd_board_swap import LENGTH, card
from sd_browser_page import ROWS
from sd_browser_start import PATH
from sd_command_service import SELECTED
from sd_files import FILE, POSITION, link
from sd_names import short_entry
from sd_position import ACTIVE, OFFSET
from sd_reopen import STATUS
from storage_replies import PAGE as SCAN, SELECT


COMPARE_PANEL_GUARDS = True
OTHER = b"1:/SECOND.GCO"
DATA = b"M115\n"*70
FIRST = (30, 65)
HOME_FILES = (270, 125)
BROWSER_BACK = (262, 160)


class SelectionCard(DialogCard, EmptyBoard):
	empty = False
	direct = False

	def stop(self, u, pc, width, stage):
		site = u.reg_read(REGS[0])
		if site == SCAN and self.empty and not self.samples and not self.schedule_ticks:
			# The real scanner will return zero matching files. Schedule the
			# calls to SysTick during the empty directory message.
			self.schedule_ticks = [0, 2999, 1]
		if site == SELECT and self.direct:
			require(u.reg_read(REGS[1]) == DIR)
			self.dialogs.append((site, self.m.string(self.m.read(DIR+4))))
			return
		super().stop(u, pc, width, stage)


def media():
	# Two distinct paths and cluster chains. Reports only, with the same
	# line lengths so that a wrong file cannot be detected from size alone.
	vol = card(b"M114\n"*70)
	root = bytearray(vol.blocks[vol.root])
	root[64:96] = short_entry(b"SECOND  GCO", 8, len(DATA))
	vol.blocks[vol.root] = bytes(root)
	fat = bytearray(vol.blocks[vol.first])
	link(fat, vol.fat, 8, 0xfffffff)
	vol.blocks[vol.first] = vol.blocks[vol.first+vol.width] = bytes(fat)
	vol.blocks[vol.data+6] = DATA.ljust(512, b"\0")
	return vol


def start(stack, sections, entries, panel):
	vol = media()
	b = SelectionCard(sections, entries, bytes(2048), False)
	b.connect(stack, panel, vol, dict(vol.blocks), False)
	b.start(0x5c)
	b.send(b"M114\n")
	idle(b)
	require(b.m.read(PAGE, 1) == 1 and not b.m.read(PRINT+5, 1))
	return b


def time_check(m, seconds, running):
	require(m.cpu.mem_read(PRINT, 6) == pack("<H4B", 0, 0, seconds, 0, running))


def second(b):
	for _ in range(1000):
		b.interrupt("systick_irq")


def fresh(b, choice, stop_on_failure):
	m = b.m
	press([b], HOME_FILES, 2)
	choose([b], FIRST, JOB)
	blocks = b.volume.blocks
	if choice != "cancel":
		action(b, REMOVE)
		blocks = card(None).blocks
		b.disk.blocks = dict(blocks)
		action(b, MOUNT)
		mounted(b)
	require(m.read(PAGE, 1) == 21 and m.read(DIALOG, 1) == 1 and m.string(SELECTED) == JOB)
	time_check(m, 0, False)
	old = b.visits.copy()
	opens, scans = len(b.opens), len(b.scans)
	if choice == "failed":
		press([b], OK, 1 if stop_on_failure else 3)
		require(b.dialogs == [(SELECT, JOB)] and b.opens[opens:] == [(JOB, 1)])
		require(not m.read(LENGTH) and not m.read(FILE+OFFSET) and not m.read(POSITION))
		require(len(b.scans) == scans)
		delta = b.visits-old
		require(delta["q5_print_time_reset"] == delta["q5_print_time_start"] == 1)
		require(delta["q5_print_time_stop"] == int(stop_on_failure))
		require(delta["q5_menu_03"] == 1 and delta["q5_menu_01"] == int(stop_on_failure))
	else:
		if choice == "empty":
			b.empty = True
			empty_touch([b], CANCEL, 1)
			require(b.scans[scans:] == [(ROOT, 0, 0), (ROOT, 1, 0)] and not m.read(ROWS, 1))
		else:
			press([b], CANCEL, 2)
			require(m.string(PATH) == ROOT and m.read(ROWS, 1) == 2 and b.scans[scans:] == b.scans[:scans])
			press([b], BROWSER_BACK, 1)
		delta = b.visits-old
		require(not b.dialogs and len(b.opens) == opens)
		require(not any(delta["q5_print_time_"+op] for op in ("reset", "start", "stop")))
		require(delta["q5_menu_02"] == 1 and not delta["q5_menu_03"])
	idle(b)
	running = choice == "failed" and not stop_on_failure
	time_check(m, 0, running)
	second(b)
	foreground([b], "one second after reply")
	time_check(m, int(running), running)
	if running:
		press([b], OPTIONS, 1)
	foreground([b], "at home")
	time_check(m, int(running), running)
	require(m.read(MENU, 1) == m.read(PAGE, 1) == 1 and not m.read(MENU+50, 1))
	require(b.visits["q5_dispatch_command"] == old["q5_dispatch_command"])
	require(b.disk.blocks == blocks and not any(op[0] for op in b.disk.transfers))
	idle(b)


def service_call(b, entry):
	"""A separate C request, outside the mapped confirmation and its clock reset."""
	m, u = b.m, b.u
	require(b.paused and not u.reg_read(arm.UC_ARM_REG_PRIMASK))
	with scratch([b]):
		state = u.context_save()
		preserved = [u.reg_read(r) for r in REGS[4:12]]
		request = pack("<III", FILE, SOURCE, 0)
		m.write(DIR, request+b"\xa5"*4)
		m.write(SOURCE, JOB+b"\0")
		u.reg_write(arm.UC_ARM_REG_SP, STACK)
		u.reg_write(arm.UC_ARM_REG_LR, EXIT | 1)
		u.reg_write(REGS[0], SELECT)
		u.reg_write(REGS[1], DIR)
		# Do not credit an independent service call to the mapped BL.
		token = REPLACEMENT.set(None)
		b.direct = True
		try:
			u.emu_start(entry | 1, EXIT, count=2000000)
			require(u.reg_read(arm.UC_ARM_REG_PC) == EXIT and u.reg_read(arm.UC_ARM_REG_SP) == STACK)
			require(preserved == [u.reg_read(r) for r in REGS[4:12]] and not u.reg_read(arm.UC_ARM_REG_PRIMASK))
			require(u.reg_read(REGS[0]) == 1 and u.mem_read(DIR, 16) == request+bytes(4))
			require(m.string(SOURCE) == JOB)
		finally:
			b.direct = False
			REPLACEMENT.reset(token)
			u.context_restore(state)


def busy(b, entry, paused):
	m = b.m
	b.send(b"M32 SECOND.GCO\n")
	second(b)
	foreground([b], "first report")
	require(b"FIRMWARE_NAME:" in b.uart[-1] and m.read(FILE+OFFSET) == 5)
	if paused:
		b.send(b"M25\n")
	require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.read(LOCKS+10, 2) == 1)
	require(m.read(FILE+ACTIVE, 1) == int(not paused) and m.read(STATUS, 1) == (2 if paused else 1))
	require(m.string(SELECTED) == OTHER and m.read(PAGE, 1) == (6 if paused else 1))
	time_check(m, 1, not paused)

	def snapshot():
		return (bytes(b.u.mem_read(FILE, 0x228)), bytes(b.u.mem_read(LENGTH, 18)),
			bytes(b.u.mem_read(LOCKS, 24)), bytes(b.u.mem_read(PRINT, 6)),
			m.string(SELECTED), m.read(PAGE, 1), m.read(STATUS, 1), len(b.opens), len(b.disk.transfers))

	before = snapshot()
	service_call(b, entry)
	require(b.dialogs == [(SELECT, JOB)] and snapshot() == before)
	second(b)
	time_check(m, 1 if paused else 2, not paused)
	if paused:
		foreground([b], "after refused selection during pause")
		require(m.read(POSITION) == m.read(FILE+OFFSET) == 5 and not m.read(FILE+ACTIVE, 1))
		b.send(b"M24\n")
		time_check(m, 1, True)
	foreground([b], "original file still selected")
	require(b"FIRMWARE_NAME:" in b.uart[-1] and m.string(SELECTED) == OTHER)
	require(m.read(POSITION) == m.read(FILE+OFFSET) == 10 and m.read(STATUS, 1) == 1)
	require(m.read(FILE+ACTIVE, 1) and len(b.opens) == before[-2])
	b.send(b"M22\n")
	idle(b)
	require(b.disk.blocks == b.volume.blocks and not any(op[0] for op in b.disk.transfers))


def verify(sections, entries, *, panel_guards=True):
	panel = ControlPanel(sections, entries)
	notice_font(panel)
	with (build.OUT/SelectionCard.executable).open("rb") as stream:
		entry = build.symbols(ELFFile(stream))["openq5_resume"]
	for choice in ("failed", "cancel", "empty"):
		with ExitStack() as stack:
			fresh(start(stack, sections, entries, panel), choice, panel_guards)
	for paused in (False, True):
		with ExitStack() as stack:
			busy(start(stack, sections, entries, panel), entry, paused)
	return dict(failed=1, stopped_on_failure=panel_guards, cancels=2, notice_ticks=3000,
		direct_refusals=2, after_resume=1)
