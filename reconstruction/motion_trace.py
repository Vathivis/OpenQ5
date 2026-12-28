"""Observe the C delta producer at the same record boundaries as the stock replay."""
from struct import pack

from elftools.elf.elffile import ELFFile
import unicorn as uc
from unicorn import arm_const as arm

import build
from machine import SRAM, require


def boundaries(entries):
	# The probe and the command queue compile separate copies of the producer.
	# Observe only the command queue. Probe completion occurs at its final wait.
	found = {}
	source = None
	with (build.OUT / "compare.elf").open("rb") as file:
		for symbol in ELFFile(file).get_section_by_name(".symtab").iter_symbols():
			if symbol["st_info"]["type"] == "STT_FILE":
				source = symbol.name
			name = symbol.name
			if name == "q5_probe_move" or (source == "delta_queue.c" and name in ("delta_store", "delta_advance")):
				require(name not in found, "Ambiguous motion boundary", name)
				found[name] = symbol["st_value"] & ~1, symbol["st_size"]
	start, size = found["q5_probe_move"]
	require(start == entries["q5_probe_move"] and size > 0, "Motion test ELF changed")
	return found["delta_store"][0], found["delta_advance"][0], range(start, start+size)


class MotionTrace:
	def __init__(self, controller, entries):
		self.controller = controller
		self.pending = None
		store, advance, self.probe = boundaries(entries)
		for pc, callback in ((store, self.start), (advance, self.publish)):
			controller.cpu.hook_add(uc.UC_HOOK_CODE, callback, None, pc, pc)

	def start(self, cpu, pc, size, data):
		self.finish()
		address = cpu.reg_read(arm.UC_ARM_REG_R0)
		xyz = self.controller.read(cpu.reg_read(arm.UC_ARM_REG_R1), "3i")
		self.pending = address, xyz

	def finish(self):
		if self.pending is None:
			return
		c = self.controller
		address, xyz = self.pending
		flags, *steps = c.read(address, "I3H")
		towers = c.read(0x20001fe0, "3i")
		change = tuple(v-last for v, last in zip(towers, c.previous))
		signed = tuple(v if flags & (1<<i) else -v for i, v in enumerate(steps))
		require(change == signed, "C queue deltas inconsistent", towers, change, signed)
		c.segments.append((xyz, towers, flags, tuple(steps)))
		c.previous = towers
		self.pending = None

	def publish(self, cpu, pc, size, data):
		self.finish()
		c = self.controller
		write, = c.read(SRAM+0xcdc, "I")
		slot = (write-1) % 8
		c.queue.append(cpu.mem_read(SRAM+slot*0x198, 0x198))
		# Match the simulated consumer at original offset 0x1f644.
		cpu.mem_write(SRAM+0xce0, pack("<II", 0, write))
