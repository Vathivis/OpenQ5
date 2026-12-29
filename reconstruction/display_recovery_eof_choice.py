"""Confirm a saved job that reaches EOF without an X/Y/E command."""
from contextlib import ExitStack
from struct import pack

import unicorn as uc
from unicorn import arm_const as arm

from display_leveling import MENU, PAGE
from display_print_test import PRINT
from display_prompts import DIALOG
from display_recovery_choice import PROBES, check_targets
from display_reset_board import POSITION as TOUCH
from machine import REGS, require
from recovery_service_test import Recovery
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import scratch
from sd_board_close_fault import DIRTY
from sd_board_job import ControlPanel
from sd_board_mount import Volume
from sd_board_resume import DONE, JOB
from sd_board_select import CANCEL, OK
from sd_card import COMPLETE, ERROR
from sd_command_service import SELECTED
from sd_files import FILE, POSITION, link
from sd_media import Disk
from sd_names import short_entry
from sd_position import ACTIVE, HEATERS, OFFSET, RECORD, floating
from sd_reopen import STATUS
from thermal_board_test import IRQS, ROOM, SYSTICK, TIM4, ThermalBoard, h, link as motion, pwm


NO_MOVE = b"M999 S1\nM104 S230\nG1 Z1 F90\n"
SAVED = b"P:0|T0:200.00|B:65.00|FanSp:0|h:3|m:7|Z:0.50|F:10.00|C:0|"
CLOCK = pack("<H4B", 3, 7, 0, 0, 0)
REPORT = b"M105\nok 0\r\nT:25.00 "
HOT = REPORT+b"/200 B:25.00 /65 B@:255 @:255\r\n"
COLD = REPORT+b"/0 B:25.00 /0 B@:0 @:0\r\n"
FATS = (1024, 5000, 70000)


class ScanBoard(Recovery):
	"""Use the normal IRQ channel outside the masked scanner."""
	supply_completion = False

	def transfer(self):
		if not self.u.reg_read(arm.UC_ARM_REG_PRIMASK):
			return super().transfer()
		require(not self.pending and not self.suspended and not self.m.read(ERROR, 2))
		self.disk.fail = False
		# Channel moves the bytes only. The alternative Disk model also
		# sets the completion byte. Do not enter an ISR with PRIMASK set.
		if self.supply_completion:
			value = Disk.transfer(self.disk)
		else:
			value = self.disk.transfer()
		_, sector, count, failed = self.disk.transfers[-1]
		require(count == 1 and not failed and not self.m.read(ERROR, 1))
		require(self.m.read(COMPLETE, 1) == self.supply_completion)
		self.masked.append(sector)
		return value

	def observe(self):
		# Start at the prompt. Capture writes inside the scan as well as
		# the values visible between polls. None of these hooks supplies a result.
		self.trace = []
		self.returns = {}
		for op in ("resume_position", "file_seek", "resume_print", "fat_unlink", "sd_write_blocks"):
			self.at(self.entries["q5_"+op], self.enter, op)
		for name, address, width in (("tool", self.m.read(HEATERS)+12, 4), ("bed", h.BED+12, 4),
				("display", 0x2000a26c, 4), ("duty", h.DUTY, 2), ("latch", pwm.LATCH, 2)):
			self.u.hook_add(uc.UC_HOOK_MEM_WRITE, self.store, (name, address, width),
				address-3, address+width-1)

	def enter(self, u, pc, width, op):
		self.trace.append(("call", op))
		lr = u.reg_read(arm.UC_ARM_REG_LR) & ~1
		if lr not in self.returns:
			self.at(lr, self.leave)
		require(not self.returns.get(lr))
		self.returns[lr] = op

	def leave(self, u, pc, width, user):
		if op := self.returns[pc]:
			self.trace.append(("return", op, u.reg_read(REGS[0]), u.reg_read(arm.UC_ARM_REG_PRIMASK)))
			self.returns[pc] = None

	def store(self, u, kind, address, size, value, field):
		name, base, width = field
		start, end = max(base, address), min(base+width, address+size)
		if end > start:
			part = (value >> (8*(start-address))) & ((1 << (8*(end-start)))-1)
			if part:
				self.trace.append(("heat", name, part << (8*(start-base))))


def medium(clusters, data=NO_MOVE, saved=SAVED):
	vol = Volume(clusters, 1, 2048)
	root = bytearray(vol.blocks[vol.root])
	fat = bytearray(vol.blocks[vol.first])
	for i, (name, content) in enumerate(((b"MKS_PFT SYS", saved.ljust(100, b"\0")), (b"PRINT   GCO", data))):
		cluster = i+4
		require(len(content) <= 512)
		root[32*(i+1):32*(i+2)] = short_entry(name, cluster, len(content))
		link(fat, vol.fat, cluster, 0xfffffff)
		vol.blocks[vol.data+cluster-2] = content.ljust(512, b"\0")
	vol.blocks[vol.root] = bytes(root)
	vol.blocks[vol.first] = vol.blocks[vol.first+vol.width] = bytes(fat)
	image = bytearray(2048)
	image[0x474:0x494] = JOB.ljust(32, b"\0")
	return image, vol


def start(stack, sections, entries, panel, vol, image, disk):
	b = ScanBoard(sections, entries, bytearray(image), False)
	b.connect(stack, panel, vol, dict(disk), False)
	b.start(0x55)
	b.check()
	require(b.opens == PROBES and not b.answers and not b.seeks)
	require(not b.m.read(FILE) and not b.m.read(LOCKS) and b.disk.blocks == disk)
	b.observe()
	return b


def prompt(b):
	m = b.m
	require(m.read(PAGE, 1) == 21 and m.read(DIALOG, 1) == 2 and m.string(SELECTED) == JOB)
	require(m.cpu.mem_read(MENU, 2) == b"\x01\x15" and m.read(MENU+50, 1) == 1)
	require(m.read(RECORD, 1) == b.eeprom[0x44c] == 0xa8 and m.cpu.mem_read(PRINT, 6) == CLOCK)
	window = m.read(DIALOG+4, 2)
	with scratch([b]):
		require(window and b.call("window_valid", [window]) == 1)
		for point, slot in ((OK, 12), (CANCEL, 14)):
			require(b.call("window_at", point) == m.read(DIALOG+slot, 2) != 0)
	return window


def quiet(m):
	require(not m.read(motion.motor.COUNT) and motion.pulses(m.events) == (0, 0, 0, 0))
	return [e for e in m.events if e[0] == "write"
		and any(e[1] == port and e[3] & bit for port, bit in pwm.PORTS[:2])]


def touch(b, point):
	# Keep all three timer streams in deadline order for the four
	# 23 ms touch samples. The next ADC pass must use this same clock.
	m = b.m
	m.write(pwm.SAMPLES, pack("<4H", ROOM, 13, ROOM, 27))
	for i in range(4):
		m.events.clear()
		if i < 3:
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
		pressed = i in (1, 2)
		require(m.read(h.TICK) == end and m.read(TOUCH+8, 1) == pressed)
		require(sum(e[0] == "touch" for e in m.events) == (8 if pressed else 16))
		if pressed:
			require((m.read(TOUCH), m.read(TOUCH+4)) == point)
		require(not quiet(m))
	b.check()
	require(not any(b.returns.values()))


def check_disk(b, image):
	m, vol = b.m, b.volume
	complete = b.supply_completion
	require(b.eeprom == image[:0x44c]+b"\xa9"+image[0x44d:])
	require(m.read(RECORD, 1) == 0xa9 and b.visits["q5_fat_unlink"] == 1)
	writes = [vol.root]
	if complete:
		writes += [vol.first, vol.first+vol.width]
		if vol.fat == 3:
			writes.append(vol.base+1)
	require([n for write, n, _, _ in b.disk.transfers if write] == writes)
	require(b.masked == [vol.data+3, vol.root]+([vol.first]+writes[1:] if complete else []))
	disk = b.disk.blocks
	require({n for n, data in disk.items() if vol.blocks.get(n) != data} == set(writes))
	root = bytearray(vol.blocks[vol.root])
	root[32] = 0xe5
	require(disk[vol.root] == root)
	fat = bytearray(vol.blocks[vol.first])
	if complete:
		link(fat, vol.fat, 4, 0)
	require(disk[vol.first] == disk[vol.first+vol.width] == fat)
	require(m.read(DIRTY, 2) == int(not complete))
	observed = [row for row in b.trace if row[0] == "return" and row[1] in
		("sd_write_blocks", "fat_unlink", "resume_print")]
	require(observed == [("return", "sd_write_blocks", 0 if complete else 4, 1)]*len(writes)+[
		("return", "fat_unlink", int(not complete), 1), ("return", "resume_print", 0xffffffff, 0)], observed)


def control(b, hot, parked):
	m = b.m
	for phase in range(4):
		if phase:
			ThermalBoard.elapsed(b, ROOM, ROOM)
			require(b.clock.count[TIM4] == 390*phase)
			edges = [("write", port, 4, bit) for port, bit in pwm.PORTS[:2]]
			require(quiet(m) == (edges*(0, 0, 2, 1)[phase] if hot else []))
		require(not b.visits["q5_dispatch_command"])
		parked(b)
		check_targets(b, (200, 65) if hot else (0, 0))
		require(m.read(h.DUTY, 2) == (0xffff if hot and phase else 0))
		require(m.read(pwm.LATCH, 2) == (0xffff if hot and phase >= 2 else 0))
	b.send(b"M105\n")
	require(b.uart[-1] == (HOT if hot else COLD))
	require(b.visits["q5_dispatch_command"] == b.visits["q5_dispatch_m"] == 1)
	require(not b.visits["q5_dispatch_g"] and not quiet(m))
	parked(b)
	if not hot:
		require(not any(row[0] == "heat" for row in b.trace), b.trace)
	b.check()


def home(b):
	m = b.m
	require(m.read(PAGE, 1) == m.read(MENU, 1) == 1 and not m.read(MENU+50, 1))
	require(m.read(0x2000c9c8, 2) and b.visits["q5_menu_01"] == 1)
	require(not m.read(FILE) and not m.read(LOCKS) and not m.read(LOCKS+10, 2))
	require(not m.read(STATUS, 1) and not m.read(FILE+ACTIVE, 1) and not m.read(PRINT+5, 1))
	require(m.read(RECORD, 1) == b.eeprom[0x44c] == 0xa9)


def reboot(sections, entries, panel, vol, old):
	image, disk = bytes(old.eeprom), dict(old.disk.blocks)
	with ExitStack() as stack:
		b = start(stack, sections, entries, panel, vol, image, disk)
		control(b, False, home)
		m = b.m
		require(m.string(SELECTED) == b"notValid" and m.cpu.mem_read(PRINT, 6) == bytes(6))
		require(not m.read(POSITION) and not m.read(FILE+OFFSET))
		require(not b.visits["q5_resume_reopen"] and not b.visits["q5_resume_print"])
		require(b.eeprom == image and b.disk.blocks == disk)
		require(not any(write for write, _, _, _ in b.disk.transfers))


def stranded(b):
	m = b.m
	require(m.read(PAGE, 1) == 21 and m.read(MENU, 1) == 1 and not m.read(MENU+50, 1))
	require(not m.read(0x2000c9c8, 2) and not b.visits["q5_menu_01"] and not b.visits["q5_menu_06"])
	require(b.visits["q5_dialog_screen"] == 1 and m.cpu.mem_read(PRINT, 6) == CLOCK)
	require(not m.read(FILE+ACTIVE, 1) and not m.read(STATUS, 1))
	require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.read(LOCKS+10, 2) == 1)
	require(not m.read(LOCKS+12) and m.read(POSITION) == m.read(FILE+OFFSET) == len(NO_MOVE))
	require(m.string(SELECTED) == JOB and b.seeks == [(0, 0, 0, 0, 0)])


def scenario(sections, entries, panel, clusters, complete):
	image, vol = medium(clusters)
	with ExitStack() as stack:
		b = start(stack, sections, entries, panel, vol, image, vol.blocks)
		b.supply_completion = complete
		window = prompt(b)
		before = bytes(b.eeprom)
		touch(b, OK)
		require(b.opens == PROBES+[(JOB, 1)] and b.answers == [JOB] and b.uart[-1] == DONE)
		prior = b.trace[:b.trace.index(("call", "file_seek"))]
		for field, target in (("tool", 200), ("bed", 65), ("display", 200)):
			require(("heat", field, floating(target)) in prior, b.trace)
		with scratch([b]):
			require(not b.call("window_valid", [window]))
			root = b.m.read(0x2000cc04, 2)
			require(root and b.call("window_at", OK) == b.call("window_at", CANCEL) == root)
		control(b, True, stranded)
		check_disk(b, before)
	reboot(sections, entries, panel, vol, b)


def verify(sections, entries):
	panel = ControlPanel(sections, entries)
	for clusters in FATS:
		for complete in (False, True):
			scenario(sections, entries, panel, clusters, complete)
	return dict(confirmed_eof=6, hot_without_window=6, dma_only=3, supplied_completion=3,
		home_restarts=6, sensor_passes=36, reports=12)
