"""Compare stock commands with calls redirected to the independent ARM library in emulation."""
from collections import Counter

import unicorn as uc
from unicorn import arm_const as arm

from build import CODE, IMPORTS
from gcode_replay import FIXTURE, commands
from leveling import Controller, STACK_BASE, memory
from machine import FLASH, SRAM, difference, require
from mesh_test import D, E


class Replay(Controller):
	"""Capture each completed move before the simulated consumer drains the queue."""
	def __init__(self, raw, single, library=None):
		self.library = library
		super().__init__(None, single, original=raw)

	def seed(self):
		if self.library:
			self.counts = attach(self, *self.library)
		super().seed()

	def dispatch(self, command):
		self.queue = []
		return super().dispatch(command)

	def observe(self, cpu, pc, size, offset):
		if offset == 0x1f644:
			slot = (self.read(SRAM+0xcdc, "I")[0]-1) % 8
			self.queue.append(cpu.mem_read(SRAM+slot*0x198, 0x198))
		super().observe(cpu, pc, size, offset)


def attach(c, sections, entries, imports, offsets):
	"""Route calls inside this emulator only. The original file stays unchanged."""
	c.cpu.mem_map(CODE, IMPORTS - CODE + 4096, uc.UC_PROT_READ | uc.UC_PROT_EXEC)
	for address, data in sections.items():
		c.cpu.mem_write(address, data)
	counts = Counter()
	def replace(cpu, pc, size, name):
		counts[name] += 1
		cpu.reg_write(arm.UC_ARM_REG_PC, entries[name] | 1)
	# The controller fixture supplies the EEPROM, UART and probe switch.
	external = {"q5_nv_read", "q5_nv_write", "q5_serial_byte", "q5_sample_endstops"}
	for name in sorted(entries.keys() - external):
		pc = FLASH + offsets[name]
		c.cpu.hook_add(uc.UC_HOOK_CODE, replace, name, pc, pc)
	for name in sorted(external):
		pc = imports.get(name, entries.get(name))
		c.cpu.hook_add(uc.UC_HOOK_CODE, c.observe, offsets[name], pc, pc)
	c.cpu.ctl_flush_tb()
	return counts


def compare(reference, actual, command, name):
	if reference != actual:
		raise AssertionError(command, name, *difference(reference, actual))


def drive(raw, sections, entries, imports, offsets, single):
	a = Replay(raw, single)
	b = Replay(raw, single, (sections, entries, imports, offsets))
	counts = b.counts
	compare(a.m.nv, b.m.nv, "startup", "EEPROM defaults")
	compare(a.cpu.mem_read(SRAM, STACK_BASE-SRAM), b.cpu.mem_read(SRAM, STACK_BASE-SRAM),
		"startup", "RAM offset")
	tests = ["M115", "M500", "G28", "M119", "G33", "G33 L0", "G33 X0 Y0 Z0.05",
		"M323 S0", "M323 S1", "G92 X1.2 Y-2.25", "M114", "G92 X0 Y0"]
	tests += [cmd for _, cmd in commands(FIXTURE)]
	# G32 S2 and M501 can select new arithmetic modes from the configuration.
	# Run the survey and motion fixture first, while the initial mode is active.
	tests += ["G33 L0", "G33 R0", "G33 L0", "G28", "G32 S2", "M500", "M501", "M114"]
	total = contacts = queued = 0
	in_fixture = True
	for command in tests:
		if command == "G32 S2":
			in_fixture = False
		if in_fixture:
			require(bool(b.read(D+0x10c, "B")[0] & 128) == single, "Unexpected tower mode", command)
		a.dispatch(command)
		b.dispatch(command)
		compare(a.serial, b.serial, command, "serial")
		compare(a.contacts, b.contacts, command, "contacts")
		compare(a.segments, b.segments, command, "segments")
		require(len(a.queue) == len(b.queue), command, "queue length")
		for i, (left, right) in enumerate(zip(a.queue, b.queue)):
			compare(left, right, command, f"queue entry {i}")
		queued += len(b.queue)
		compare(a.m.writes, b.m.writes, command, "EEPROM writes")
		compare(a.m.nv, b.m.nv, command, "EEPROM data")
		# Compare the entire queue, including the acceleration fields, along
		# with the other globals. Each compiler can use the stack differently.
		compare(a.cpu.mem_read(SRAM, STACK_BASE-SRAM), b.cpu.mem_read(SRAM, STACK_BASE-SRAM),
			command, "RAM offset")
		if command == "G33":
			require(len(b.contacts) == 21, "Missing stock survey contacts")
			memory(b)
		if command == "G33 X0 Y0 Z0.05":
			require(b.read(E+0x546+12*4, "i") == (7,), "Center edit did not add four steps")
		if command == "G33 R0":
			require(b.read(E+0x546, "25i") == (0,)*25, "Mesh not reset")
		if command == "G32 S2":
			require(len(b.contacts) == 3, "Missing plane measurements")
		total += len(b.segments)
		contacts += len(b.contacts)
	require(total > 0 and queued > 0 and all(counts["q5_" + name] for name in (
		"derive_config", "store_probe_defaults", "settings_store",
		"mesh_list", "mesh_edit", "mesh_reset", "z_correction", "delta_towers", "plan_ramps",
		"set_g92_offsets", "report_endstops", "apply_rotation", "undo_rotation")), counts)
	return dict(mode="single" if single else "double", commands=len(tests), segments=total,
		contacts=contacts, queued=queued, redirected=dict(sorted(counts.items())))


def verify(raw, sections, entries, imports, offsets):
	return [drive(raw, sections, entries, imports, offsets, single) for single in (False, True)]
