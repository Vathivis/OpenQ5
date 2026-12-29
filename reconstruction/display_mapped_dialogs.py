"""Run mapped Q5 file confirmations using the real compiled file and print services."""
from contextlib import ExitStack
from io import BytesIO
from pathlib import Path
from struct import pack

from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB
from elftools.elf.elffile import ELFFile
from unicorn import arm_const as arm

import build
from display_leveling import PAGE
from display_mapped_actions import WithResources, preserved
from display_print_test import PRINT
from display_prompts import DIALOG
from machine import FLASH, REGS, require
from mapped_jobs import FIRST, MappedJobs, enter, hook
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import BUFFER, call, press, scratch
from sd_board_complete import foreground
from sd_board_job import ControlPanel
from sd_board_mount import compare
from sd_board_restore import RESTART, SAVED_AT
from sd_board_select import CANCEL, OK
from sd_command_service import SELECTED
from sd_confirmation_test import HOME_FILES, JOB, ROW, TEMP, Prompt, media as files_card
from sd_files import FILE, POSITION
from sd_position import ACTIVE, OFFSET, RECORD
from sd_provider_pending_controls import CLOCK, Pending, cold, media, prompt, retained, state
from sd_reopen import STATUS
from storage_replies import RECOVER, SELECT, SITES, START

ADAPTERS = build.IMPORTS-0x2000
SELECTIONS = {SELECT: "panel_select", RECOVER: "panel_recover"}
# These are ordinary direct callees of the visible event handler.
LINKED = tuple("q5_"+name for name in (
	"text_background", "window_valid", "window_delete", "print_time_reset", "print_time_start",
	"menu_03", "set_flow", "set_speed", "resume_position", "file_seek", "resume_print",
	"clear_backward", "menu_06", "dialog_screen", "menu_01", "menu_back", "fat_unlink", "nv_write"))


def adapters(resume):
	source = Path(__file__).with_name("selection_arguments.c")
	obj = build.OUT/"selection_arguments.o"
	target = obj.with_suffix(".elf")
	build.zig("clang", *build.FLAGS, "-I", build.SRC, "-c", source, "-o", obj)
	build.zig("ld.lld", "--fatal-warnings", "--entry=panel_select", f"-Ttext={ADAPTERS:#x}",
		f"--defsym=openq5_resume={resume | 1:#x}", obj, "-o", target)
	elf = ELFFile(BytesIO(target.read_bytes()))
	code = elf.get_section_by_name(".text")
	require(code["sh_addr"] == ADAPTERS and 0 < len(code.data()) <= 4096)
	require(not any(sym.name and sym["st_shndx"] == "SHN_UNDEF"
		for sym in elf.get_section_by_name(".symtab").iter_symbols()))
	names = build.symbols(elf)
	gates = {site: names[key] & ~1 for site, key in SELECTIONS.items()}
	require(all(ADAPTERS <= pc < ADAPTERS+len(code.data()) for pc in gates.values()))
	return code.data(), gates


class Dialogs(MappedJobs):
	def __init__(self, raw, offsets):
		super().__init__(raw, offsets)
		self.code, self.gates = adapters(self.resume)
		decoder = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
		for site in SELECTIONS:
			pc = SITES[site]
			op, = decoder.disasm_lite(self.body[pc-FIRST:pc-FIRST+4], pc)
			require(op == (pc, 4, "bl", "#0x12ca"))
		self.checks = 0

	def install(self, b):
		self.frame, self.results, self.messages = None, [], []
		self.attach(b.m, b.entries, (START,), callers=("q5_dialog_event",), linked=LINKED)
		hook(b.m, self.stock["q5_dialog_event"], self.message, b)
		for site in (SELECT, RECOVER, START):
			pc = FLASH+SITES[site]
			if site != START:
				hook(b.m, pc, self.invoke, site)
			hook(b.m, pc+4, self.returned, site)

	def message(self, u, pc, width, b):
		self.messages.append(bytes(u.mem_read(u.reg_read(REGS[0]), 12)))

	def invoke(self, u, pc, width, site):
		require(width == 4 and pc == FLASH+SITES[site] and self.frame is None)
		require(u.reg_read(REGS[0]) == FILE and not (u.reg_read(arm.UC_ARM_REG_SP) & 7))
		self.frame = site, preserved(u)
		if site == START:
			super().invoke(u, pc, width, site)
			return
		require(u.reg_read(REGS[1]) == SELECTED and not u.reg_read(REGS[2]))
		self.calls[site] += 1
		u.reg_write(arm.UC_ARM_REG_LR, (pc+4) | 1)
		enter(u, pc, width, self.gates[site])

	def returned(self, u, pc, width, site):
		require(self.frame == (site, preserved(u)))
		result = u.reg_read(REGS[0])
		require(result == 1 if site == START else result in (0, 1))
		self.results.append((site, result))
		self.frame = None

	def check(self, boards, label):
		a, b = boards
		compare(boards, label)
		require(self.frame is None and a.commands == b.commands)
		require(a.chip.access == b.chip.access and a.served == b.served and a.masked == b.masked)
		if isinstance(a, Pending):
			require(a.answers == b.answers and a.targets == b.targets and a.seeks == b.seeks)
		else:
			require(a.dialogs == b.dialogs and a.scans == b.scans)
		for board in boards:
			board.check()
		self.checks += 1


def start(stack, sections, entries, panel, route, driver, volume, image, disk):
	boards = []
	for mapped in (True, False):
		b = driver(sections, dict(entries), bytearray(image), driver == Prompt)
		if mapped:
			route.install(b)
		b.connect(stack, WithResources(panel) if mapped else panel, volume, dict(disk), False)
		if mapped:
			require(b.u.mem_read(FLASH+0x25960, 0x368) == route.body[0x25960-FIRST:0x25cc8-FIRST])
		b.start(0x55)
		if driver == Pending:
			b.observe_targets()
		boards.append(b)
	route.check(boards, "first poll")
	return boards


def inactive(boards, route):
	# Send the current handles, but change one dispatch condition at
	# a time. These independent frames must end before a service call.
	m = boards[0].m
	window, ok = m.read(DIALOG+4, 2), m.read(DIALOG+12, 2)
	require(window and ok and window != ok)
	for code, source, data in ((0x25, ok, 2), (0x26, ok, 1), (0x26, window, 2)):
		message = pack("<IHHI", code, window, source, data)
		with scratch(boards):
			for b in boards:
				b.m.write(BUFFER, message)
				b.m.events.clear()
				b.call("dialog_event", (BUFFER,))
		route.check(boards, (code, source, data))
		require(route.messages[-1] == message and not route.results and m.read(PAGE, 1) == 21)


def fresh(stack, sections, entries, panel, route, k, missing):
	v = files_card(sections, entries, k)
	boards = start(stack, sections, entries, panel, route, Prompt, v, bytes(2048), v.blocks)
	a, b = boards
	m = a.m
	foreground(boards, "Home")
	press(boards, HOME_FILES, 2)
	press(boards, ROW, 21)
	require(m.read(DIALOG, 1) == 1 and m.string(SELECTED) == JOB)
	inactive(boards, route)
	if missing:
		with scratch(boards):
			call(boards, 0, "fat_unlink", SELECTED)
	else:
		press(boards, CANCEL, 2)
		route.check(boards, "fresh Cancel")
		require(not route.results and not a.dialogs and not m.read(PRINT+5, 1))
		press(boards, ROW, 21)
	before = dict(a.disk.blocks)
	press(boards, OK, 3)
	route.check(boards, "fresh OK")
	require(a.opens[-1] == (JOB, 1) and m.read(PRINT+5, 1) == 1 and before == a.disk.blocks)
	require(a.uart[-1] == b"FlowMultiply:100\r\nSpeedMultiply:100\r\n")
	if missing:
		# The original continuation does not undo its timer and page.
		# The independent guarded policy is covered separately.
		require(route.results == [(SELECT, 0)] and a.dialogs == [(SELECT, JOB)])
		require(not m.read(FILE) and not m.read(LOCKS) and not m.read(STATUS, 1))
		require(not m.read(FILE+ACTIVE, 1))
	else:
		require(route.results == [(SELECT, 1), (START, 1)])
		require(a.dialogs == [(SELECT, JOB), (START, JOB)])
		require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.read(STATUS, 1) == m.read(FILE+ACTIVE, 1) == 1)
		foreground(boards, "selected file input")
		route.check(boards, "M105")
		require(a.uart[-1] == TEMP and m.read(POSITION) == m.read(FILE+OFFSET) == 5)


def resume(stack, sections, entries, panel, route, k, cancel):
	v, image, disk = media(k)
	baseline = dict(disk)
	if not cancel:
		# Only the selected file is missing. The card recovery record
		# and the saved name in EEPROM still belong to PRINT.GCO.
		root = bytearray(baseline[v.root])
		root[64] = 0xe5
		baseline[v.root] = bytes(root)
	boards = start(stack, sections, entries, panel, route, Pending, v, image, baseline)
	a, b = boards
	m = a.m
	for unit in boards:
		prompt(unit, baseline)
	initial = retained(a)
	inactive(boards, route)
	if cancel:
		press(boards, CANCEL, 1)
		route.check(boards, "recovery Cancel")
		require(not route.results and not a.answers and not a.seeks and not m.read(FILE) and not m.read(LOCKS))
		require(m.read(RECORD, 1) == a.eeprom[0x44c] == 0xa9 and a.disk.blocks[v.root][32] == 0xe5)
		cold(a)
		return
	press(boards, OK, 21)
	route.check(boards, "missing job")
	state(a, 21, 0, 0, CLOCK)
	require(route.results == [(RECOVER, 0)] and a.answers == [JOB] and a.opens[-1] == (JOB, 1))
	require(m.string(SELECTED) == JOB and m.read(DIALOG, 1) == 2 and not m.read(FILE) and not m.read(LOCKS))
	require(not a.seeks and a.disk.blocks == baseline and retained(a) == initial)
	cold(a)
	for unit in boards:
		unit.send(b"M22\n")
	route.check(boards, "release")
	for unit in boards:
		unit.disk.blocks = dict(disk)
		unit.send(b"M21\n")
	route.check(boards, "remount")
	press(boards, OK, 6)
	route.check(boards, "recovery OK")
	state(a, 6, 4, 0, CLOCK)
	require(route.results == [(RECOVER, 0), (RECOVER, 1)] and a.answers == [JOB, JOB])
	require([s[0] for s in a.seeks] == [SAVED_AT, RESTART] and a.targets and not a.played)
	require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.read(POSITION) == m.read(FILE+OFFSET) == RESTART)
	require(m.string(SELECTED) == JOB and retained(a) == initial and a.disk.blocks == disk)


def verify(sections, entries, raw, offsets):
	route = Dialogs(raw, offsets)
	require(max(at+len(blob) for at, blob in sections.items()) < ADAPTERS)
	sections = {**sections, ADAPTERS: route.code}
	panel = ControlPanel(sections, entries)
	boots = 0
	for k in (1000, 5000, 90000):
		for test in (fresh, resume):
			for variant in (False, True):
				with ExitStack() as stack:
					test(stack, sections, entries, panel, route, k, variant)
				boots += 2
	require(route.calls == {SELECT: 6, START: 3, RECOVER: 6})
	return dict(boots=boots, checks=route.checks, requests=dict(route.calls),
		adapter_bytes=len(route.code), ignored_messages=36, cancelled=6)
