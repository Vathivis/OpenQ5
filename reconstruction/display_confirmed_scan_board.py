"""Compare the mapped recovery caller after a supplied yes and a real file open."""
from contextlib import ExitStack
from struct import pack

from unicorn import arm_const as arm

from display_leveling import MENU, PAGE
from display_print_test import PRINT
from display_prompts import DIALOG
from display_reset_board import POSITION as TOUCH
from machine import REGS, require
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import call, scratch
from sd_board_close_fault import DIRTY
from sd_board_job import ControlPanel
from sd_board_mount import NAMES, Volume, compare, models, send
from sd_board_recover import ready
from sd_board_restore import SeekBoard
from sd_board_resume import DONE, JOB, MOVE
from sd_board_select import CANCEL, OK
from sd_browser_event import SELECTED
from sd_card import COMPLETE, ERROR
from sd_files import FILE, POSITION, link
from sd_media import Disk
from sd_names import short_entry
from sd_position import ACTIVE, AXES, HEATERS, MOUNTED, OFFSET, RECORD, floating
from sd_reopen import STATUS
from thermal_board_test import IRQS, ROOM, SYSTICK, TIM4, ThermalBoard, h, link as motion, pwm


NO_MOVE = b"M999 S1\nM104 S230\nG1 Z1 F90\n"
VALID = b"M114\n"+MOVE+b"M105\n"
SAVED = b"P:0|T0:200.00|B:65.00|FanSp:0|h:3|m:7|Z:0.50|F:10.00|C:0|"
CLOCK = pack("<H4B", 3, 7, 0, 0, 0)
HOT = b"M105\nok 0\r\nT:25.00 /200 B:25.00 /65 B@:255 @:255\r\n"
COLD = b"M105\nok 0\r\nT:25.00 /0 B:25.00 /0 B@:0 @:0\r\n"


class DialogScan(SeekBoard):
	def watch(self, complete):
		self.supply_completion = complete
		self.results = []
		self.waiting = {}
		for op in ("resume_print", "fat_unlink", "sd_write_blocks"):
			self.at(self.entries["q5_"+op], self.enter, op)

	def enter(self, u, pc, width, op):
		lr = u.reg_read(arm.UC_ARM_REG_LR) & ~1
		if lr not in self.waiting:
			self.at(lr, self.leave)
		require(not self.waiting.get(lr))
		self.waiting[lr] = op

	def leave(self, u, pc, width, user):
		if op := self.waiting[pc]:
			self.results.append((op, u.reg_read(REGS[0]), u.reg_read(arm.UC_ARM_REG_PRIMASK)))
			self.waiting[pc] = None

	def seeking(self, u, pc, width, user):
		super().seeking(u, pc, width, user)
		if u.reg_read(REGS[0]) == FILE:
			# Check the targets at seek entry, before normal EOF handling.
			require(self.m.read(self.m.read(HEATERS)+12) == floating(200))
			require(self.m.read(h.BED+12) == floating(65))

	def transfer(self):
		if not self.u.reg_read(arm.UC_ARM_REG_PRIMASK):
			return super().transfer()
		# The normal IRQ sender cannot run under the scan's interrupt mask.
		# Only the second peripheral model supplies the completion byte.
		require(not self.pending and not self.suspended and not self.m.read(ERROR, 2))
		self.disk.fail = False
		value = Disk.transfer(self.disk) if self.supply_completion else self.disk.transfer()
		_, sector, count, failed = self.disk.transfers[-1]
		require(count == 1 and not failed and not self.m.read(ERROR, 1))
		require(self.m.read(COMPLETE, 1) == self.supply_completion)
		self.masked.append(sector)
		return value


def medium(clusters, data):
	vol = Volume(clusters, 1, 2048)
	root = bytearray(vol.blocks[vol.root])
	fat = bytearray(vol.blocks[vol.first])
	for i, (name, content) in enumerate(((b"MKS_PFT SYS", SAVED.ljust(100, b"\0")), (b"PRINT   GCO", data))):
		cluster = i+4
		root[32*(i+1):32*(i+2)] = short_entry(name, cluster, len(content))
		link(fat, vol.fat, cluster, 0xfffffff)
		vol.blocks[vol.data+cluster-2] = content.ljust(512, b"\0")
	vol.blocks[vol.root] = bytes(root)
	vol.blocks[vol.first] = vol.blocks[vol.first+vol.width] = bytes(fat)
	image = bytearray(2048)
	image[0x474:0x494] = JOB.ljust(32, b"\0")
	return image, vol


def prompt(stack, systems, panel, vol, image, complete):
	boards = []
	for code, entries, raw in systems:
		b = DialogScan(code, entries, image, True, raw)
		b.connect(stack, panel, vol, dict(vol.blocks), False)
		b.watch(complete)
		b.start(0x55)
		b.check()
		m = b.m
		require(b.opens == [(p, 1) for p in NAMES] and m.string(SELECTED) == JOB)
		require(m.read(PAGE, 1) == 21 and m.read(MENU, 2) == 0x1501 and m.read(DIALOG, 1) == 2)
		require(m.read(RECORD, 1) == b.eeprom[0x44c] == 0xa8 and m.cpu.mem_read(PRINT, 6) == CLOCK)
		require(not m.read(FILE+MOUNTED, 1) and not m.read(FILE) and not m.read(LOCKS))
		require(not b.answers and not b.seeks and not b.calls)
		boards.append(b)
	compare(boards, "saved path, no mounted input")
	with scratch(boards):
		call(boards, 1, "window_valid", m.read(DIALOG+4, 2))
		for point, slot in ((OK, 12), (CANCEL, 14)):
			call(boards, m.read(DIALOG+slot, 2), "window_at", *point)
	return boards


def sample(b, point, index):
	m = b.m
	m.events.clear()
	if index < 3:
		b.bus.point(*point)
	else:
		b.bus.release()
	end = m.read(h.TICK)+23
	while m.read(h.TICK) < end:
		base = b.clock.first()
		if base != SYSTICK:
			m.write(base+16, 1, 2)
		b.interrupt(IRQS[base])
		b.clock.advance(m, base)
	b.respond()
	b.run_to_poll(b.resume)
	down = index in (1, 2)
	require(m.read(h.TICK) == end and m.read(TOUCH+8, 1) == down)
	require(sum(e[0] == "touch" for e in m.events) == (8 if down else 16))
	if down:
		require((m.read(TOUCH), m.read(TOUCH+4)) == point)
	b.check()


def check_card(b, mode, before):
	vol, disk = b.volume, b.disk.blocks
	masked = mode != "cancel"
	scan = mode == "valid"
	results = []
	writes = []
	if scan:
		require(b.eeprom == before and not b.visits["q5_fat_unlink"])
		require(b.masked == [vol.data+3])
	else:
		require(b.eeprom == before[:0x44c]+b"\xa9"+before[0x44d:])
		complete = b.supply_completion or not masked
		writes = [vol.root]
		if complete:
			writes.extend((vol.first, vol.first+vol.width))
			if vol.fat == 3:
				writes.append(vol.base+1)
		results += [("sd_write_blocks", 0 if complete else 4, int(masked))]*len(writes)
		results.append(("fat_unlink", int(not complete), int(masked)))
		root = bytearray(vol.blocks[vol.root])
		root[32] = 0xe5
		require(disk[vol.root] == root)
		fat = bytearray(vol.blocks[vol.first])
		if complete:
			link(fat, vol.fat, 4, 0)
		require(disk[vol.first] == disk[vol.first+vol.width] == fat)
		require(b.m.read(DIRTY, 2) == int(not complete))
		expected = [vol.data+3, vol.root]+([vol.first]+writes[1:] if complete else [])
		require(b.masked == (expected if masked else []))
	if masked:
		results.append(("resume_print", 0 if scan else 0xffffffff, 0))
	require(b.results == results and not any(b.waiting.values()), mode, b.results, results)
	require([n for write, n, _, _ in b.disk.transfers if write] == writes)
	require({n for n, data in disk.items() if vol.blocks.get(n) != data} == set(writes))


def parked(b, mode, phase):
	m = b.m
	confirmed = mode != "cancel"
	paused = mode == "valid"
	require(b.answers == ([1] if confirmed else []) and not b.calls)
	require(m.cpu.mem_read(PRINT, 6) == CLOCK and not m.read(FILE+ACTIVE, 1))
	require(m.read(RECORD, 1) == b.eeprom[0x44c] == (0xa8 if paused else 0xa9))
	require(m.read(STATUS, 1) == (4 if paused else 0))
	require(m.read(FILE) == m.read(LOCKS) == (VOLUME if confirmed else 0))
	require(m.read(LOCKS+10, 2) == int(confirmed) and not m.read(LOCKS+12))
	position = 5 if paused else len(NO_MOVE) if confirmed else 0
	require(m.read(POSITION) == m.read(FILE+OFFSET) == position)
	seeks = [(0, 0, 0, 0, 0)] if confirmed else []
	if paused:
		seeks.append((5, 5+len(MOVE), 5, 0, 1))
		require(m.cpu.mem_read(AXES, 16) == pack("<4f", 1, 2, 0.5, 1))
	require(b.seeks == seeks)
	require(m.read(PAGE, 1) == (6 if paused else 21 if confirmed else 1))
	require(m.read(MENU+50, 1) == int(paused) and m.read(MENU, 1) == (3 if paused else 1))
	require(m.read(m.read(HEATERS)+12) == floating(200 if confirmed else 0))
	require(m.read(h.BED+12) == floating(65 if confirmed else 0))
	require(m.read(h.DUTY, 2) == (0xffff if confirmed and phase else 0))
	require(m.read(pwm.LATCH, 2) == (0xffff if confirmed and phase >= 2 else 0))
	require(not m.read(motion.motor.COUNT) and motion.pulses(m.events) == (0, 0, 0, 0))
	if phase < 4:
		require(b.clock.count[TIM4] == (390*phase if phase else 313))
		edges = [e for e in m.events if e[0] == "write"
			and any(e[1] == port and e[3] & bit for port, bit in pwm.PORTS[:2])]
		pair = [("write", port, 4, bit) for port, bit in pwm.PORTS[:2]]
		require(edges == (pair*(0, 0, 2, 1)[phase] if confirmed else []))
	b.check()


def run(systems, panel, clusters, mode, complete):
	data = VALID if mode == "valid" else NO_MOVE
	image, vol = medium(clusters, data)
	with ExitStack() as stack:
		boards = prompt(stack, systems, panel, vol, image, complete)
		m = boards[0].m
		window = m.read(DIALOG+4, 2)
		before = bytes(boards[0].eeprom)
		if mode != "cancel":
			# Separate call frame, then a size and one success reply. No
			# implementation is assumed at the absent selection target.
			ready(boards, data)
		for index in range(4):
			for b in boards:
				sample(b, CANCEL if mode == "cancel" else OK, index)
			compare(boards, (mode, "touch", index))
		for b in boards:
			require(b.uart[-1] == (DONE if mode == "eof" else b""), b.uart[-1])
			check_card(b, mode, before)
			parked(b, mode, 0)
		if mode == "eof":
			with scratch(boards):
				call(boards, 0, "window_valid", window)
				for point in (OK, CANCEL):
					call(boards, m.read(0x2000cc04, 2), "window_at", *point)
		for phase in range(1, 4):
			for b in boards:
				ThermalBoard.elapsed(b, ROOM, ROOM)
				parked(b, mode, phase)
			compare(boards, (mode, phase))
		require(not boards[-1].visits["q5_dispatch_command"])
		send(boards, b"M105\n")
		for b in boards:
			require(b.uart[-1] == (COLD if mode == "cancel" else HOT))
			parked(b, mode, 4)
			check_card(b, mode, before)
		require(boards[-1].visits["q5_dispatch_command"] == boards[-1].visits["q5_dispatch_m"] == 1)


def verify_board(sections, entries, raw=None, offsets=None):
	panel = ControlPanel(sections, entries)
	systems = tuple(models(sections, entries, raw, offsets))
	for clusters in (1024, 5000, 70000):
		for mode, complete in (("eof", False), ("eof", True), ("valid", False), ("cancel", False)):
			run(systems, panel, clusters, mode, complete)
	return 12*9
