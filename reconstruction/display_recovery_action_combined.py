"""Queue panel release and mount while recovery confirmation is pending."""
from contextlib import ExitStack
from display_action_provider import ACTION, HEAD, MOUNT, REMOVE, TICKS, TIMEOUT, action, mounted, released
from display_print_test import PRINT
from display_recovery_choice import PROBES, check_targets
from display_recovery_eof_choice import CLOCK, FATS, IRQS, SYSTICK, ScanBoard, control, medium, prompt, quiet, touch
from display_recovery_guard_checked import USABLE, live_home, paused
from display_serial_recovery_held import check_card
from machine import REGS, require
from sd_blocks import LOCKS
from sd_board_job import ControlPanel
from sd_board_resume import FAN, JOB, MOVE
from sd_board_select import CANCEL, OK
from sd_command_service import SELECTED
from sd_files import FILE, POSITION
from sd_position import ACTIVE, floating
from sd_reopen import STATUS


class Pending(ScanBoard):
	def connect(self, *args):
		super().connect(*args)
		self.operations = []

	def stop(self, u, pc, width, stage):
		site = u.reg_read(REGS[0])
		if site in ACTION:
			require(u.reg_read(REGS[1]) == FILE)
			m = self.m
			self.operations.append((site, m.read(HEAD, 1), m.read(TICKS), m.read(TIMEOUT)))
			return
		super().stop(u, pc, width, stage)


def boot(stack, sections, entries, panel, image, vol, disk):
	b = Pending(sections, entries, bytearray(image), False)
	b.connect(stack, panel, vol, dict(disk), False)
	b.start(0x55)
	b.check()
	require(b.opens == PROBES and not b.answers and not b.seeks)
	require(not b.m.read(FILE) and not b.m.read(LOCKS) and b.disk.blocks == disk)
	b.observe()
	return b


def item(b, site):
	# The batch 100 helper supplies exactly one SysTick. Run earlier
	# deadlines first so the next touch and ADC pass still use the same time.
	while (base := b.clock.first()) != SYSTICK:
		b.m.write(base+16, 1, 2)
		b.interrupt(IRQS[base])
		b.clock.advance(b.m, base)
	action(b, site)
	b.clock.advance(b.m, SYSTICK)


def cold(b, registered):
	m = b.m
	if registered:
		mounted(b)
	else:
		released(b)
	require(not m.read(FILE) and not m.read(LOCKS) and not m.read(LOCKS+12))
	require(not m.read(STATUS, 1) and not m.read(FILE+ACTIVE, 1) and not m.read(POSITION))
	require(not m.read(PRINT+5, 1) and not m.read(FAN, 1) and not quiet(m))
	check_targets(b, (0, 0))


def release(b, remount):
	window = prompt(b)
	initial = bytes(b.eeprom)
	n = len(b.disk.transfers)
	for site in ((REMOVE, MOUNT) if remount else (REMOVE,)):
		item(b, site)
		cold(b, site == MOUNT)
		require(not b.uart[-1] and not b.trace and prompt(b) == window)
		require(b.eeprom == initial and b.disk.blocks == b.volume.blocks)
		require(b.opens == PROBES and not b.answers and not b.seeks)
		require(not b.visits["q5_print_time_start"] and not b.visits["q5_dispatch_command"])
		if site == REMOVE:
			require(len(b.disk.transfers) == n)
		else:
			require(len(b.disk.transfers) > n and not any(op[0] for op in b.disk.transfers[n:]))


def respond(b, point, remount):
	m = b.m
	initial = bytes(b.eeprom)
	n = len(b.disk.transfers)
	touch(b, point)
	require(not b.uart[-1] and m.cpu.mem_read(PRINT, 6) == CLOCK)
	require(not m.read(FAN, 1) and m.string(SELECTED) == JOB)
	require(b.answers == ([JOB] if point == OK else []))
	require(b.opens == PROBES+([(JOB, 1)] if point == OK else []))
	if point == CANCEL:
		require(not b.seeks and not b.visits["q5_resume_position"])
		require(("return", "fat_unlink", 0 if remount else 12, 0) in b.trace)
		cold(b, remount)
		control(b, False, live_home)
	elif not remount:
		require(not b.seeks and not b.trace and not b.visits["q5_resume_position"])
		cold(b, False)
		control(b, False, prompt)
	else:
		require(b.seeks == [(0, 0, 0, 0, 0), (5, 5+len(MOVE), 5, 0, 1)])
		require(m.read(FILE+16) == 5 and m.read(LOCKS+8, 2) == 2)
		last = b.trace.index(("return", "resume_print", 0, 0))
		require(not any(e[0] == "heat" for e in b.trace[:last]))
		require(b.trace[last+1:] == [("heat", "bed", floating(65)), ("heat", "tool", floating(200)),
			("heat", "display", floating(200))])
		control(b, True, paused)
	if remount:
		check_card(b, initial, point)
	else:
		require(b.disk.blocks == b.volume.blocks and len(b.disk.transfers) == n)
		expected = initial if point == OK else initial[:0x44c]+b"\xa9"+initial[0x44d:]
		require(b.eeprom == expected)
	require(not b.visits["q5_print_time_start"] and not m.read(FAN, 1))


def exercise(sections, entries, panel, clusters, remount, point):
	image, vol = medium(clusters, USABLE)
	with ExitStack() as stack:
		b = boot(stack, sections, entries, panel, image, vol, vol.blocks)
		mounted(b)
		release(b, remount)
		respond(b, point, remount)
		image, disk = bytes(b.eeprom), dict(b.disk.blocks)
	with ExitStack() as stack:
		# Use the exact retained EEPROM and card, even if Cancel could
		# not remove mks_pft.sys from the unregistered drive.
		b = boot(stack, sections, entries, panel, image, vol, disk)
		cold(b, True)
		if remount and point == CANCEL:
			require(not b.m.read(PRINT, 6) and b.m.string(SELECTED) == b"notValid")
			control(b, False, live_home)
			require(b.eeprom == image)
		else:
			control(b, False, prompt)
			require(b.eeprom == image[:0x44c]+b"\xa8"+image[0x44d:])
			require(image[0x44c] == (0xa9 if point == CANCEL else 0xa8))
		require(not b.answers and not b.seeks and b.opens == PROBES and not b.operations)
		require(b.disk.blocks == disk and not any(op[0] for op in b.disk.transfers))


def verify(sections, entries):
	panel = ControlPanel(sections, entries)
	for clusters in FATS:
		for remount in (False, True):
			for point in (OK, CANCEL):
				exercise(sections, entries, panel, clusters, remount, point)
	return dict(releases=12, mounts=6, ok_retries=3, ok_restores=3, cancel_reappears=3,
		home_restarts=3, prompt_restarts=9, sensor_passes=72)
