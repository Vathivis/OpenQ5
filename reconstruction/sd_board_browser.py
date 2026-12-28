"""Follow the browser from reset with measured FAT paths and supplied page inputs."""
from collections import deque
from contextlib import ExitStack, contextmanager
from struct import pack

from unicorn import arm_const as arm

from display_leveling import PAGE
from display_panel_linked import HOME_KEYS, HOME_SMALL, image_counts, test_flash
from display_prompts import DIALOG
from display_reset_board import PanelDevice, touch
from display_resources_linked import PanelResources
from machine import EXIT, FLASH, Machine, REGS, require
from sd_blocks import LOCKS, VOLUME
from sd_board_mount import Volume, compare, models as systems_for, send
from sd_board_touch import JobBoard
from sd_browser_event import SELECTED
from sd_browser_media import MODELS, make, models
from sd_browser_page import NAMES, REVERSE, ROWS, STATE, TYPES
from sd_browser_start import BASE, COUNT, CURSOR, DEPTH, LEVELS, PATH, WINDOW
from sd_independent import Files, Independent
from sd_init import command_list
from sd_open import CFG, SAMPLE
import storage_replies as service

ROOT = b"1:"
ICONS = (0x47f74, 0x47f84, 0x47f98, 0x47fa8, 0x47fb4)
STAGES = (service.PAGE, service.NEXT, service.PREVIOUS)
WRAPPED = 0x2000c964
# Keep the separate directory objects and file handles above all linked globals.
DIR, INFO, LONG, SOURCE = 0x2000d000, 0x2000d040, 0x2000d100, 0x2000d300
DONE, BUFFER, HANDLE, STACK = 0x2000d400, 0x2000d500, 0x2000d900, 0x2000f000


class BrowserPanel(PanelDevice):
	def __init__(self, sections, entries):
		self.resources = PanelResources(Machine(sections, {}), entries)
		self.extra = {FLASH+0x25884: b"%d/%d\0", FLASH+0x2582c: b"%u\0", FLASH+0x254c8: b"%u\0",
			FLASH+0x26114: b"\0"}
		icons = [(name, 32, 35) for name in HOME_SMALL]
		icons.extend((name, 78, 104) for name in HOME_KEYS+ICONS)
		self.files = test_flash(self.extra, icons, 0)
		self.files.update({0: pack("<I", 0xaa558761), 0x600000: bytes(4)})


def media(sections, entries, clusters=90000):
	source = Files(Independent(sections, entries), clusters, 2, 1, 2048)
	make(source)
	volume = Volume(clusters, 1, 2048)
	require(volume.data == source.data and volume.width == source.width)
	volume.blocks = dict(source.disks[0].blocks)
	return volume


class BrowserBoard(JobBoard):
	sites = STAGES

	def connect(self, *args):
		super().connect(*args)
		self.inputs = deque()
		self.scans = []
		self.probes = 0
		self.at(self.entries["q5_display_file_name"], self.label)
		if self.original:
			for stage in self.sites:
				self.at(FLASH+service.SITES[stage], self.stop, stage)

	def label(self, u, pc, width, user):
		# Menu titles also use this formatter, with a different line width.
		if u.reg_read(REGS[2]) == 8:
			require(u.reg_read(REGS[1]) == 16)
			self.m.events.append(("browser-label", self.m.string(u.reg_read(REGS[0]))))

	def stop(self, u, pc, width, stage):
		site = stage if self.original else u.reg_read(REGS[0])
		if site not in self.sites:
			return super().stop(u, pc, width, stage)
		require(not self.original or (width == 4 and pc == FLASH+service.SITES[site]))
		require(site == service.request(self.m, self.original, stage))
		self.supply(site)
		if self.original:
			u.reg_write(arm.UC_ARM_REG_PC, (pc+4) | 1)
		else:
			u.reg_write(REGS[0], 1)
			u.reg_write(arm.UC_ARM_REG_PC, u.reg_read(arm.UC_ARM_REG_LR))

	def supply(self, site):
		# Each tuple is one explicit register/memory input for an application BL.
		require(self.inputs, "Unexpected browser request", site)
		expected, folder, cursor, count, entry = self.inputs.popleft()
		m = self.m
		require((site, m.string(PATH), m.read(CURSOR), m.read(ROWS, 1)) == (expected, folder, cursor, count),
			site, m.string(PATH), m.read(CURSOR), m.read(ROWS, 1), expected, folder, cursor, count)
		require(m.read(DEPTH, 1) == folder.count(b"/") and not m.read(COUNT))
		if entry is None:
			m.write(STATE, 2, 1)
		else:
			path, content = entry
			require(count < 5 and len(path) < 100 and path.startswith(folder+b"/"))
			m.write(NAMES+200*count, path+b"\0")
			m.write(TYPES+count, int(content is None), 1)
			m.write(ROWS, count+1, 1)
			m.write(STATE, 1, 1)
		self.scans.append((site, folder, cursor, count, entry and entry[0]))

	def call(self, operation, args):
		# Run an independent mapped call while the main loop is parked. Never
		# run it inside openq5_resume or infer the missing service algorithm.
		u = self.u
		require(self.paused and u.reg_read(arm.UC_ARM_REG_SP) > STACK)
		require(not u.reg_read(arm.UC_ARM_REG_PRIMASK) and len(args) <= 4)
		save = u.context_save()
		preserved = [u.reg_read(r) for r in REGS[4:12]]
		for reg, value in zip(REGS, args):
			u.reg_write(reg, value)
		u.reg_write(arm.UC_ARM_REG_SP, STACK)
		u.reg_write(arm.UC_ARM_REG_LR, EXIT | 1)
		u.emu_start(self.entries["q5_"+operation] | 1, EXIT, count=2000000)
		require(u.reg_read(arm.UC_ARM_REG_PC) == EXIT and u.reg_read(arm.UC_ARM_REG_SP) == STACK)
		require(not u.reg_read(arm.UC_ARM_REG_PRIMASK) and preserved == [u.reg_read(r) for r in REGS[4:12]])
		result = u.reg_read(REGS[0])
		u.context_restore(save)
		self.probes += 1
		return result


@contextmanager
def scratch(boards):
	saved = []
	for board in boards:
		require(board.u.reg_read(arm.UC_ARM_REG_SP) > STACK)
		saved.append(bytes(board.u.mem_read(DIR, STACK-DIR)))
		board.m.write(DIR, bytes(STACK-DIR))
	try:
		yield
	finally:
		for board, block in zip(boards, saved, strict=True):
			board.m.write(DIR, block)


def call(boards, wanted, name, *args):
	for board in boards:
		board.m.events.clear()
		first = len(board.card.commands)
		result = board.call(name, args)
		require(result == wanted, name, result, wanted)
		actual = command_list(e for e in board.m.events if e[0] == "write")
		require(actual == board.card.commands[first:], name, actual)
		require(board.u.mem_read(DIR, 0xc00) == boards[0].u.mem_read(DIR, 0xc00))
		board.check()
	compare(boards, (name, args))
	return boards[0].m


def directory(boards, folder, expected):
	with scratch(boards):
		for b in boards:
			b.m.write(SOURCE, folder+b"\0")
		call(boards, 0, "directory_open", DIR, SOURCE)
		items = []
		for path, content in [*expected, (None, None)]:
			for b in boards:
				b.m.write(INFO, b"\xcd"*24+pack("<II", LONG, 512))
				b.m.write(LONG, b"\x7e"*512)
			m = call(boards, 0, "directory_read", DIR, INFO)
			base = m.string(LONG) or m.string(INFO+9)
			if not base:
				require(path is None)
				break
			require(folder+b"/"+base == path and len(content or b"") == m.read(INFO))
			require((content is None) == bool(m.read(INFO+8, 1) & 16))
			items.append((folder+b"/"+base, content))
		require(items == expected and not m.read(LOCKS))
		return items


def selected(boards, entry):
	path, content = entry
	with scratch(boards):
		for board in boards:
			require(board.m.string(SELECTED) == path)
		m = call(boards, 0, "file_open", HANDLE, SELECTED, 1)
		require(m.read(LOCKS) == VOLUME and m.read(HANDLE+12) == len(content))
		call(boards, 0, "file_read", HANDLE, BUFFER, len(content)+1, DONE)
		require(m.read(DONE) == len(content) and m.cpu.mem_read(BUFFER, len(content)) == content)
		call(boards, 0, "file_close", HANDLE)
		require(not m.read(HANDLE) and not m.read(LOCKS))


def press(boards, point, page):
	touch(boards, *point, page)
	compare(boards, point)
	for board in boards:
		require(not board.inputs and board.scans == boards[0].scans)
		require(board.chip.access == boards[0].chip.access and not board.calls)
		board.check()


def paint(boards, point, stage, folder, first, items, page):
	reverse = stage == service.PREVIOUS
	expect = list(reversed(items)) if reverse else list(items)
	if len(expect) < 5:
		expect.append(None)
	for board in boards:
		for index, item in enumerate(expect):
			cursor = first-index if reverse else first+index
			board.inputs.append((stage, folder, cursor, index, item))
	press(boards, point, 2)
	for board in boards:
		m = board.m
		level = LEVELS+12*folder.count(b"/")
		require(m.read(level+8) == page and m.read(REVERSE, 1) == reverse)
		require(m.read(ROWS, 1) == len(items) and m.read(WINDOW, 2))
		require(m.read(STATE, 1) == (2 if len(items) < 5 else 1))
		require(m.read(CURSOR) == (max(0, first-len(expect)) if reverse else first+len(expect)))
		for i, (path, data) in enumerate(items):
			slot = 4-i if reverse else i
			require(m.read(BASE+24*i, 2) and m.string(NAMES+200*slot) == path)
			require(m.read(TYPES+slot, 1) == (data is None))
		require(not m.read(LOCKS))
	m = boards[0].m
	require([e[1] for e in m.events if e[0] == "browser-label"] == [name for name, _ in items])
	first_icon = len(HOME_KEYS+HOME_SMALL)
	image_counts(m, first_icon, 3, 78*104)
	folders = sum(data is None for _, data in items)
	image_counts(m, first_icon+3, 1, 78*104*folders)
	image_counts(m, first_icon+4, 1, 78*104*(len(items)-folders))


def boot(stack, systems, panel, volume, cls=BrowserBoard):
	boards = []
	for code, entries, raw in systems:
		board = cls(code, entries, bytes(2048), True, raw)
		board.connect(stack, panel, volume, volume.blocks, False)
		board.start(0x5c)
		board.check()
		require(board.m.read(VOLUME, 1) == volume.fat and board.m.read(PAGE, 1) == 1)
		require(board.disk.blocks == volume.blocks and not board.scans)
		boards.append(board)
	compare(boards, "browser reset")
	send(boards, b"M114\n")
	image_counts(boards[0].m, len(HOME_SMALL), 4, 78*104)
	return boards


def folders(boards):
	root = directory(boards, ROOT, [(CFG, SAMPLE), (MODELS, None)])
	paint(boards, (270, 125), service.PAGE, ROOT, 0, root, 0)
	entries = directory(boards, MODELS, models())
	paint(boards, (102, 65), service.PAGE, MODELS, 0, entries[:5], 0)
	return entries


def verify(sections, entries, raw=None, offsets=None):
	volume = media(sections, entries)
	panel = BrowserPanel(sections, entries)
	with ExitStack() as stack:
		boards = boot(stack, systems_for(sections, entries, raw, offsets), panel, volume)
		rows = folders(boards)
		paint(boards, (185, 162), service.NEXT, MODELS, 5, rows[5:10], 1)
		paint(boards, (185, 162), service.NEXT, MODELS, 10, rows[10:], 2)
		# The short last page disables another forward request.
		before = len(boards[0].scans)
		press(boards, (185, 162), 2)
		require(len(boards[0].scans) == before)
		paint(boards, (103, 162), service.PREVIOUS, MODELS, 9, rows[5:10], 1)
		press(boards, (261, 70), 21)
		path = rows[8][0]
		for board in boards:
			require(board.m.read(DIALOG, 1) == 1 and board.m.string(SELECTED) == path)
			require(board.m.string(WRAPPED) == path[:32]+b"\n"+path[32:])
		selected(boards, rows[8])
		send(boards, b"M114\n")
		for board in boards:
			require(board.disk.blocks == volume.blocks and board.m.read(PAGE, 1) == 21)
			require(not board.masked and not board.m.read(LOCKS))
			board.check()
		visits = boards[-1].visits
		require(visits["q5_directory_open"] == 2 and visits["q5_directory_read"] == 17)
		require(visits["q5_display_file_name"] >= 20 and visits["q5_dialog_screen"] == 1)
		board = boards[0]
		return dict(resets=1, commands=2, touches=7, scans=len(board.scans), probes=board.probes,
			sdio=len(board.served), eeprom=board.chip.access.total())
