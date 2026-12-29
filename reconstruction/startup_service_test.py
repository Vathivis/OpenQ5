"""Observe the OpenQ5 constructor between the motion and serial initializers."""
from contextlib import ExitStack
from struct import pack_into, unpack

from board_link import CONFIG_FILE, CONSTRUCTOR, GLOBALS_SIZE
from boot_check import STACK
from card_job_test import ControlPanel, Services
from machine import REGS, SRAM, require
from sd_blocks import LOCKS, VOLUME, VOLUMES
from sd_board_job import CURSOR, HISTORY
from sd_files import FILE
from sd_position import ACTIVE, OFFSET

STOP = 0x2000ff80


class StartupTrace:
	"""Compare globals and reserved RAM at existing instruction boundaries."""
	guard = False
	checked = False

	def stop(self, u, pc, width, stage):
		site = u.reg_read(REGS[0])
		if site == CONSTRUCTOR:
			require(not self.stages and not self.checked)
			require(self.visits["q5_init_timer_objects"] == self.visits["q5_init_motion_objects"] == 1)
			require(not self.m.read(CURSOR) and not self.m.read(VOLUMES+4))
			self.globals = u.mem_read(SRAM, GLOBALS_SIZE)
			self.high = u.mem_read(STACK, SRAM+65536-STACK)
			self.first = len(self.m.events)
		elif site == CONFIG_FILE:
			require(self.checked and self.visits["q5_serial_init"] == 1)
			require(self.m.read(CURSOR) == HISTORY and self.m.read(VOLUMES+4) == VOLUME)
		super().stop(u, pc, width, stage)

	def visit(self, u, pc, size, data):
		super().visit(u, pc, size, data)
		if pc != self.entries["q5_serial_init"]:
			return
		require(self.stages == [CONSTRUCTOR] and not self.checked)
		require(self.visits["q5_volume_register"] == 1 and not self.visits["q5_sd_init"])
		require(self.m.events[self.first:] == [("boundary", CONSTRUCTOR, 0)])
		# Ignore only the stack. No changes to timer objects, console
		# fields, history entries, padding or earlier RAM are expected.
		pack_into("<I", self.globals, CURSOR-SRAM, HISTORY)
		pack_into("<I", self.globals, VOLUMES+4-SRAM, VOLUME)
		if self.guard:
			i = STOP-STACK
			self.high[i:i+4] = bytes(4)
			self.high[i+100:i+103] = bytes(3)
		require(self.globals == u.mem_read(SRAM, GLOBALS_SIZE))
		require(self.high == u.mem_read(STACK, len(self.high)))
		self.checked = True


class GuardedStartup(StartupTrace, Services):
	guard = True


def history(sections, entries):
	from cold_start import outputs_off, profile_volume
	from simulated_stop_test import PROFILE_DATA, off, poll
	# A feed change exercises G1 position recording without requesting
	# a step. A pause must preserve the next slot, a new job must reset it.
	line = b"G1 F600\n"
	start = b"M32 PRINT.GCO\n"
	for clusters, fill in ((1024, 0), (7000, 0x5c), (70000, 0xff)):
		volume, _ = profile_volume(sections, entries, clusters, PROFILE_DATA, job=(b"1:/PRINT.GCO", line*25))
		b = GuardedStartup(sections, entries, bytes(2048), True)
		m = b.m
		with ExitStack() as stack:
			b.connect(stack, ControlPanel(sections, entries), volume, dict(volume.blocks), False)
			b.start(fill)
			require(b.checked and m.read(CURSOR) == HISTORY and not m.read(FILE))
			outputs_off(b)
			b.send(start)
			require(m.read(FILE) == VOLUME and m.read(FILE+ACTIVE, 1))
			slots = [0]*20
			for i in range(22):
				m.events.clear()
				require(not poll(b))
				slots[i%20] = offset = (i+1)*len(line)
				cursor = HISTORY+4*((i+1)%20)
				require(b.visits["q5_record_position"] == i+1)
				require(m.read(FILE+OFFSET) == offset and m.read(CURSOR) == cursor)
				require(unpack("<20I", b.u.mem_read(HISTORY, 80)) == tuple(slots))
				outputs_off(b)
				if i == 18:
					for command, active in ((b"M25\n", 0), (b"M24\n", 1)):
						b.send(command)
						require(m.read(FILE+ACTIVE, 1) == active)
						require(m.read(FILE+OFFSET) == offset and m.read(CURSOR) == cursor)
						outputs_off(b)
			b.send(b"M22\n")
			require(not m.read(FILE) and not m.read(LOCKS) and m.read(CURSOR) == HISTORY+8)
			b.send(b"M21\n")
			b.send(start)
			require(m.read(CURSOR) == HISTORY and m.read(FILE+ACTIVE, 1) and not m.read(FILE+OFFSET))
			outputs_off(b)
			b.send(b"M112\n")
			off(m)
			b.check()
	return dict(boots=3, positions=66, wraps=3, pauses=3, fresh=3)
