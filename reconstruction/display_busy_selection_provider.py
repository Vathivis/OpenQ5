"""Follow busy file touches and a serial start inside an open confirmation."""
from contextlib import ExitStack
from struct import pack

from display_leveling import MENU, PAGE, UI
from display_print_test import PRINT
from display_prompts import DIALOG
from display_samples import TICKS
from display_selection_provider import BROWSER_BACK, FIRST, HOME_FILES, OTHER, SelectionCard, media, second
from machine import REGS, require
from recovery_service_test import Recovery, fixture
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import ROOT, press
from sd_board_complete import foreground
from sd_board_job import ControlPanel, TOGGLE
from sd_board_mount import PFT
from sd_board_restore import RESTART, SAVED_AT, media as recovered_media
from sd_board_resume import JOB, MOVE, OUTPUTS, TAIL
from sd_board_select import CANCEL, OK, choose
from sd_browser_page import NAMES, ROWS, TYPES
from sd_browser_start import DEPTH, PATH, WINDOW
from sd_files import FILE, POSITION, link
from sd_names import short_entry
from sd_position import ACTIVE, OFFSET
from sd_reopen import STATUS
from sd_command_service import SELECTED
from storage_replies import PAGE as SCAN, SELECT, START


COMPARE_PANEL_GUARDS = True
SPEED, FLOW = 0x200020c8, 0x200020cc
FOLDER = b"1:/MODELS"
NESTED = FOLDER+b"/OTHER.GCO"
SECOND = (103, 65)
DIRECTORY = (181, 65)


def add_folder(vol, blocks, recovered):
	# A second selectable file and a subdirectory are required on both
	# cards. Keep the existing recovery file and fragmented chain intact.
	root = bytearray(blocks[vol.root])
	fat = bytearray(blocks[vol.first])
	if recovered:
		root[96:128] = short_entry(b"SECOND  GCO", 12, 5)
		link(fat, vol.fat, 12, 0xfffffff)
		blocks[vol.data+10*vol.size] = b"M105\n".ljust(512, b"\0")
	slot = 4 if recovered else 3
	root[32*slot:32*(slot+1)] = short_entry(b"MODELS     ", 10, 0, 16)
	link(fat, vol.fat, 10, 0xfffffff)
	link(fat, vol.fat, 11, 0xfffffff)
	blocks[vol.root] = bytes(root)
	blocks[vol.first] = blocks[vol.first+vol.width] = bytes(fat)
	entries = (short_entry(b".          ", 10, 0, 16)+short_entry(b"..         ", 0, 0, 16)
		+short_entry(b"OTHER   GCO", 11, 5))
	blocks[vol.data+8*vol.size] = entries.ljust(512, b"\0")
	blocks[vol.data+9*vol.size] = b"M105\n".ljust(512, b"\0")


class BrowsingRecovery(Recovery):
	def connect(self, *args):
		super().connect(*args)
		self.dialogs = []

	def stop(self, u, pc, width, stage):
		site = u.reg_read(REGS[0])
		if site == SCAN:
			require(u.reg_read(REGS[1]) == FILE)
			self.scans.append(self.m.string(PATH))
		elif site in (SELECT, START):
			self.dialogs.append((site, self.m.string(SELECTED)))
		else:
			super().stop(u, pc, width, stage)


def boot(stack, sections, entries, panel, kind):
	recovered = kind == "recovered"
	if recovered:
		vol = recovered_media()
		image, disk = fixture(vol)
		sector = vol.data+2*vol.size
		disk[sector] = disk[sector].replace(b"|h:0|m:0|", b"|h:2|m:9|")
		b = BrowsingRecovery(sections, entries, image, False)
	else:
		vol = media()
		disk = dict(vol.blocks)
		b = SelectionCard(sections, entries, bytes(2048), False)
	add_folder(vol, disk, recovered)
	b.connect(stack, panel, vol, disk, False)
	b.start(0x55)
	if recovered:
		require(b.seeks == [(SAVED_AT, 0, SAVED_AT, 0, 0), (RESTART, RESTART+len(MOVE), RESTART, 0, 1)])
	else:
		b.send(b"M114\n")
		if kind != "later":
			b.send(b"M32 SECOND.GCO\n")
			second(b)
			foreground([b], "first report from second job")
			require(b"FIRMWARE_NAME:" in b.uart[-1] and b.m.read(FILE+OFFSET) == 5)
			if kind == "paused":
				b.send(b"M25\n")
	b.send(b"M220 S137\n")
	b.send(b"M221 S82\n")
	require(b.m.read(SPEED) == 137 and b.m.read(FLOW) == 82)
	return b


def show(b, page):
	# M25 and automatic recovery arrive on page 6. Enter a chosen menu
	# through its C constructor, without fabricating navigation clicks
	# or changing any job, clock, handle or selected name.
	for operation in ("menu_clear", f"menu_{page:02d}"):
		b.m.events.clear()
		b.call(operation, ())
	foreground([b], ("display fixture", page))
	require(b.m.read(PAGE, 1) == page)


def file_id(m):
	# Exclude the read position, current cluster, sector and data window.
	return (bytes(m.cpu.mem_read(FILE, 8)), bytes(m.cpu.mem_read(FILE+12, 8)),
		bytes(m.cpu.mem_read(FILE+28, 12)), bytes(m.cpu.mem_read(LOCKS, 12)))


def location(m, target):
	require(m.read(POSITION) == m.read(FILE+OFFSET) == target, target, m.read(POSITION), m.read(FILE+OFFSET))


def directory(m, nested):
	require(m.read(PAGE, 1) == 2 and m.read(WINDOW, 2))
	require(m.string(PATH) == (FOLDER if nested else ROOT) and m.read(DEPTH, 1) == int(nested))
	paths = [NESTED] if nested else [JOB, OTHER, FOLDER]
	require(m.read(ROWS, 1) == len(paths))
	for i, path in enumerate(paths):
		require(m.string(NAMES+200*i) == path and m.read(TYPES+i, 1) == int(path == FOLDER))


def open_browser(b, kind):
	m = b.m
	if kind in ("paused", "recovered"):
		require(m.read(PAGE, 1) == 6)
		show(b, 1)
	press([b], HOME_FILES, 2)
	directory(m, False)
	if kind == "later":
		choose([b], FIRST, JOB)
		b.send(b"M32 SECOND.GCO\n")
		second(b)
		require(m.read(PAGE, 1) == 21 and m.read(DIALOG, 1) == 1 and m.string(SELECTED) == OTHER)


def original_input(b, kind, current):
	m = b.m
	if kind in ("paused", "recovered"):
		clock = bytes(m.cpu.mem_read(PRINT, 5))
		show(b, 6)
		press([b], TOGGLE, 5)
		require(m.cpu.mem_read(PRINT, 5) == clock and m.read(PRINT+5, 1))
	if kind == "recovered":
		# The existing recovery fixture starts at a move crossing the
		# fragmented file boundary. Run the board's simulated timers.
		pos = RESTART
		for line, output in zip(TAIL, OUTPUTS, strict=True):
			foreground([b], line)
			pos += len(line)
			location(m, pos)
			require(b.uart[-1] == output)
		require(len(b.seeks) == 2 and m.read(PRINT, 2) == 2 and m.read(PRINT+2, 1) == 9)
	else:
		pos = m.read(POSITION)
		foreground([b], "another report from SECOND.GCO")
		location(m, pos+5)
		require(b"FIRMWARE_NAME:" in b.uart[-1])
	require(m.read(STATUS, 1) == m.read(FILE+ACTIVE, 1) == 1)
	require(m.string(SELECTED) == current and m.read(SPEED) == 137 and m.read(FLOW) == 82)


def exercise(b, kind, guarded):
	m = b.m
	status = {"running": 1, "paused": 2, "recovered": 4, "later": 1}[kind]
	running = status == 1
	current = JOB if status == 4 else OTHER
	alternative = OTHER if status == 4 else JOB
	point = SECOND if status == 4 else FIRST
	open_browser(b, kind)
	require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.read(LOCKS+10, 2) == 1)
	require(m.read(FILE+16) == (5 if status == 4 else 8))
	identity = file_id(m)
	prior = b.visits.copy()
	opens = list(b.opens)
	origin = m.read(TICKS)
	offset = m.read(POSITION)
	overrides = bytes(m.cpu.mem_read(UI+0x1e4, 8))
	require(offset == {"running": 25, "later": 0, "paused": 5, "recovered": RESTART}[kind])

	def state(touches, name=current, reset=False):
		require(file_id(m) == identity and b.opens == opens and m.string(SELECTED) == name)
		require(m.read(STATUS, 1) == status and m.read(FILE+ACTIVE, 1) == int(running))
		location(m, offset+20*touches if running else offset)
		if reset:
			require(m.read(SPEED) == m.read(FLOW) == m.read(UI+0x1e4) == m.read(UI+0x1e8) == 100)
			require(m.read(PRINT, 6) == 1 << 40)
			return
		require(m.read(SPEED) == 137 and m.read(FLOW) == 82)
		require(m.cpu.mem_read(UI+0x1e4, 8) == overrides and not b.dialogs)
		seconds = 1+int(running)*(m.read(TICKS)//1000-origin//1000)
		wanted = (2, 9, 0) if status == 4 else (0, 0, seconds)
		require(m.cpu.mem_read(PRINT, 6) == pack("<H4B", *wanted, 0, running))

	state(0)
	if not guarded:
		late = kind == "later"
		if not late:
			press([b], point, 21)
			state(1, alternative)
		requested = current if late else alternative
		press([b], OK, 3)
		require(b.dialogs == [(SELECT, requested)])
		require(b"FlowMultiply:100\r\nSpeedMultiply:100\r\n" in b.uart[-1])
		state(1 if late else 2, requested, reset=True)
		delta = b.visits-prior
		require(delta["q5_print_time_reset"] == delta["q5_set_speed"] == delta["q5_set_flow"] == 1)
		if running:
			pos = m.read(POSITION)
			foreground([b], "old handle after refused job")
			require(b"FIRMWARE_NAME:" in b.uart[-1] and m.string(SELECTED) == requested)
			location(m, pos+5)
		return

	if kind == "later":
		# The serial job was accepted after the browser populated the dialog.
		controls = bytes(m.cpu.mem_read(DIALOG+4, 12))
		press([b], OK, 21)
		require(m.read(DIALOG, 1) == 1 and m.cpu.mem_read(DIALOG+4, 12) == controls)
		state(1)
		press([b], CANCEL, 2)
		state(2)
		directory(m, False)
		touches = 2
	else:
		touches = 0

	for nested, tap in ((False, point), (True, FIRST)):
		if nested:
			press([b], DIRECTORY, 2)
			touches += 1
			state(touches)
		directory(m, nested)
		handle = m.read(WINDOW, 2)
		count = len(b.scans)
		press([b], tap, 2)
		touches += 1
		state(touches)
		directory(m, nested)
		require(m.read(WINDOW, 2) == handle and len(b.scans) == count)
	press([b], BROWSER_BACK, 2)
	directory(m, False)
	state(touches+1)
	press([b], BROWSER_BACK, 1)
	require(m.read(MENU, 1) == 1 and not m.read(MENU+50, 1))
	state(touches+2)
	delta = b.visits-prior
	require(not any(delta["q5_"+name] for name in ("dialog_screen", "print_time_start", "print_time_reset",
		"print_time_stop", "set_flow", "set_speed", "file_open", "file_close")))
	# Resumed moves update the recovery file twice. Opening it for write
	# is independent of the retained read handle for the job itself.
	require(not any(write for write, *_ in b.disk.transfers))
	original_input(b, kind, current)
	writes = [n for write, n, _, _ in b.disk.transfers if write]
	if status == 4:
		vol = b.volume
		sector = vol.data+2*vol.size
		require(b.opens == opens+[(PFT, 0x12)]*2 and writes == [sector, vol.root]*2)
		require(b.disk.blocks[sector].startswith(b"P:1042|") and b"|Z:2.00|" in b.disk.blocks[sector][:100])
		require(b.eeprom[0x474:0x494] == JOB.ljust(32, b"\0"))
	else:
		require(b.opens == opens and not writes)
	require(file_id(m) == identity and not b.dialogs)


def verify(sections, entries, *, panel_guards=True):
	panel = ControlPanel(sections, entries)
	for kind in ("running", "paused", "recovered", "later"):
		with ExitStack() as stack:
			b = boot(stack, sections, entries, panel, kind)
			exercise(b, kind, panel_guards)
			b.check()
	if panel_guards:
		return dict(blocked_touches=8, held_dialogs=1, cancels=1, folder_returns=4, continued_files=4)
	return dict(overwritten_paths=3, timer_resets=4, override_resets=4, refused=4)
