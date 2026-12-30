"""Compare stock, redirected and independent C runs of the same Q5 commands."""
from collections import Counter
from struct import pack, unpack_from

import unicorn as uc
from unicorn import arm_const as arm

from build import CODE, IMPORTS
from command_evidence import Evidence
from gcode_replay import FIXTURE, commands
from leveling import Controller, STACK_BASE, memory
from machine import FLASH, SRAM, difference, require
from mesh_test import D, E
from motion_trace import MotionTrace
from progress import PARTIAL


class Replay(Controller):
	"""Capture each completed move before the simulated consumer drains the queue."""
	def __init__(self, raw, single, library=None):
		self.library = library
		self.independent = raw is None
		if self.independent:
			self.command_start = library[1]["q5_ascii_command"]
		super().__init__(None, single, original=raw, program=self.install if self.independent else None)

	def install(self, cpu):
		sections, entries, imports, offsets = self.library
		require(not imports, "Unresolved application calls", imports)
		load_sections(cpu, sections)
		# The inherited fixture calls the tower and settings functions by
		# their old address. Resolve these before starting any instructions.
		return {FLASH+offset: entries[name] for name, offset in offsets.items() if name in entries}

	def seed(self):
		self.motion = None
		if self.library:
			# The stock stop is the BL to idle_service after dispatch. The
			# rebuilt parser reaches the same service through its linked entry.
			_, entries, _, _ = self.library
			self.motion = MotionTrace(self, entries)
			self.command_stop = entries["q5_idle_service"]
			self.counts, self.linked = attach(self, *self.library)
		super().seed()
		if self.independent:
			require(all(start >= CODE or end < 0x08000000 for start, end, _ in self.cpu.mem_regions()),
				"Unexpected mapping in the stock flash range")

	def dispatch(self, command):
		self.queue = []
		output = super().dispatch(command)
		require(not self.motion or self.motion.pending is None, command, "Unpublished delta segment")
		return output

	def observe(self, cpu, pc, size, offset):
		if offset == 0x10860 and self.motion and cpu.reg_read(arm.UC_ARM_REG_LR) in self.motion.probe:
			self.complete_motion()
		if offset == 0x1f644:
			slot = (self.read(SRAM+0xcdc, "I")[0]-1) % 8
			self.queue.append(cpu.mem_read(SRAM+slot*0x198, 0x198))
		super().observe(cpu, pc, size, offset)


def load_sections(cpu, sections):
	end = max(address+len(data) for address, data in sections.items())
	cpu.mem_map(CODE, (end-CODE+4095) & ~4095, uc.UC_PROT_READ | uc.UC_PROT_EXEC)
	for address, data in sections.items():
		cpu.mem_write(address, data)


def attach(c, sections, entries, imports, offsets):
	"""Count linked calls and simulate the same peripherals on both rebuilt paths."""
	require(not imports, "Missing application functions", imports)
	if not c.independent:
		load_sections(c.cpu, sections)
	counts = Counter()
	linked = Counter()
	def replace(cpu, pc, size, data):
		name = redirects.get(pc)
		if name is not None:
			counts[name] += 1
			cpu.reg_write(arm.UC_ARM_REG_PC, entries[name] | 1)

	def entered(cpu, pc, size, data):
		name = names.get(pc)
		if name is not None:
			linked[name] += 1

	# The controller fixture supplies the EEPROM, UART, switch and motion completion.
	external = {"q5_nv_read", "q5_nv_write", "q5_serial_byte", "q5_sample_endstops",
		"q5_wait_motion", "q5_relative_move", "q5_stop_machine", "q5_home_axes"}
	# Count entries in the linked C code separately. The planner, for example,
	# now calls the ramp code directly, without passing through a stock address.
	# Calls and tail branches start new basic blocks. Use one address map
	# per executable region instead of scanning a hook for every symbol.
	names = {entries[name]: name for name in entries.keys() - external - PARTIAL.keys()}
	c.cpu.hook_add(uc.UC_HOOK_BLOCK, entered, None, CODE, IMPORTS-1)
	# The compiled parser calls dispatch directly. Record this visit at the
	# linked function so each replay still checks for a dispatched command.
	pc = entries["q5_dispatch_command"]
	c.cpu.hook_add(uc.UC_HOOK_CODE, c.observe, offsets["q5_dispatch_command"], pc, pc)
	# C takes explicit parameters for the original r6 bitmap bias and r7 glyph buffer.
	# Original comparisons return flags. Unsigned division leaves the remainder
	# in R2:R3. The formatter takes a callback in its own executable.
	special = {"q5_display_bitmap", "q5_proportional_glyph",
		"q5_level_visit",
		"q5_uint_float_tail", "q5_uint_double_tail",
		"q5_construct_array", "q5_run_constructors",
		"q5_load_runtime", "q5_initial_store", "q5_clear_regions", "q5_expand_regions",
		"q5_reset_handler", "q5_application_start",
		"q5_double_equal", "q5_double_compare", "q5_double_reverse_compare", "q5_uint64_divmod",
		"q5_float_equal", "q5_float_compare_flags", "q5_float_reverse_flags",
		"q5_format_send", "q5_format_fields", "q5_int64_divmod", "q5_periodic_service"}
	redirects = {FLASH+offsets[name]: name for name in entries.keys() - external - PARTIAL.keys() - special}
	if not c.independent:
		c.cpu.hook_add(uc.UC_HOOK_BLOCK, replace, None, FLASH+0x8000, CODE-1)
	for name in sorted(external):
		pc = entries[name]
		c.cpu.hook_add(uc.UC_HOOK_CODE, c.observe, offsets[name], pc, pc)
	c.cpu.ctl_flush_tb()
	return counts, linked


def compare(reference, actual, command, name):
	if reference != actual:
		raise AssertionError(command, name, *difference(reference, actual))


def compare_state(a, b, step):
	compare(a.serial, b.serial, step, "serial")
	compare(a.m.writes, b.m.writes, step, "EEPROM writes")
	compare(a.m.nv, b.m.nv, step, "EEPROM data")
	# Compare the entire queue, including the acceleration fields, along
	# with the other globals. Each compiler can use the stack differently.
	compare(a.cpu.mem_read(SRAM, STACK_BASE-SRAM), b.cpu.mem_read(SRAM, STACK_BASE-SRAM),
		step, "RAM offset")


def machines(raw, single, library):
	"""Use the stock run as the reference when the local archive is available."""
	if raw is None:
		return [Replay(None, single, library)]
	return [Replay(raw, single), Replay(raw, single, library), Replay(None, single, library)]


def compare_step(group, step):
	first = group[0]
	for actual in group[1:]:
		compare_state(first, actual, step)
		compare(first.contacts, actual.contacts, step, "contacts")
		compare(first.segments, actual.segments, step, "segments")
		require(len(first.queue) == len(actual.queue), step, "queue length")
		for i, (left, right) in enumerate(zip(first.queue, actual.queue)):
			compare(left, right, step, f"queue entry {i}")


def startup(raw, sections, entries, imports, offsets, evidence):
	"""Start the settings initializer with controlled EEPROM contents, after board setup."""
	cases = {"blank": 118, "erased": 169, "valid": 0, "v3": 105, "v12": 75, "checksum": 169, "marker": 118}
	for state, writes in cases.items():
		group = machines(raw, False, (sections, entries, imports, offsets))
		for c in group:
			c.dispatch("M500")
			data = bytearray(c.m.nv)
			data[0] = int(state != "marker")
			if state in ("v3", "v12"):
				data[105] = int(state[1:])
			data[104] = ((sum(data[:1100])-data[104]) & 255) ^ (state == "checksum")
			if state in ("blank", "erased"):
				data[:] = bytes([255 if state == "erased" else 0])*len(data)
			c.cpu.mem_write(E, bytes(data))
			c.m.nv[:] = data
			c.m.writes.clear()
			c.m.call(offsets["q5_settings_init"]+0x7c)
		compare_step(group, state)
		require(group[-1].linked["q5_settings_init"] == 1 and len(group[-1].m.writes) == writes, state)
		if raw is not None:
			require(group[1].counts["q5_settings_init"] == 1, "Missing settings redirect", state)
		evidence.record("settings", state, group[0])
	return cases


def extruder_origin(raw, sections, entries, imports, offsets, single):
	"""Check the planned E coordinate before the first G28 on a fresh machine."""
	group = machines(raw, single, (sections, entries, imports, offsets))
	# The Q5 uses 367 steps/mm and truncates each requested E position.
	for line, e in (("M83", 0), ("G92 E0", 0), ("G92 E1.25", 458), ("G92 E-1.25", -458),
			("G20", -458), ("G92 E1.0", 9321), ("G21", 9321), ("G92 E0", 0)):
		for c in group:
			xyz = c.read(D+0x8c, "3i"), c.read(D+0xf0, "3f")
			c.dispatch(line)
			require((c.read(D+0x8c, "3i"), c.read(D+0xf0, "3f")) == xyz, line, "XYZ changed")
			require(c.read(D+0x98, "i") == (e,) and not c.queue and not c.segments, line, "E reset")
		compare_step(group, line)


def drive(raw, sections, entries, imports, offsets, single, evidence):
	group = machines(raw, single, (sections, entries, imports, offsets))
	b = group[-1]
	mode = "single" if single else "double"
	counts = group[1].counts if raw is not None else Counter()
	for other in group[1:]:
		compare_state(group[0], other, "startup")
	# Supply a separate print and travel acceleration for each axis.
	# The startup tests also exercise the original zero-acceleration case.
	for c in group:
		acceleration = (800, 800, 800, 1000, 1200, 1200, 1200, 1000)
		steps = [v*(367 if i%4 == 3 else 80) for i, v in enumerate(acceleration)]
		c.cpu.mem_write(D+0x4c, pack("<8f", *acceleration))
		c.cpu.mem_write(D+0x6c, pack("<8I", *steps))
	tests = ["M115", "M500", "G28", "M119", "M220 S120", "M220 S100", "M221 S95", "M221 S100",
		"G33", "G33 L0", "G33 X0 Y0 Z0.05",
		"M323 S0", "M323 S1", "G92 X1.2 Y-2.25", "M114", "G92 X0 Y0"]
	tests += [cmd for _, cmd in commands(FIXTURE)]
	# G32 S2 and M501 can select new arithmetic modes from the configuration.
	# Run the survey and motion fixture first, while the initial mode is active.
	tests += ["G33 L0", "G33 R0", "G33 L0", "G28", "G32 S2", "M500", "M501",
		"M206 T0 P105 S16", "M206 T1 P893 S20", "M206 T2 P125 S0", "M206 T3 P808 X18",
		"M501", "G28", "G90", "G1 X12 Y-7 Z20 F4500", "G1 X0 Y0 Z20", "M114", "G30", "M502"]
	total = contacts = queued = 0
	in_fixture = True
	for command in tests:
		if command == "G32 S2":
			in_fixture = False
		if in_fixture:
			require(bool(b.read(D+0x10c, "B")[0] & 128) == single, "Unexpected tower mode", command)
		for c in group:
			c.dispatch(command)
		compare_step(group, command)
		evidence.record(mode, command, group[0])
		queued += len(b.queue)
		if command == "G33":
			require(len(b.contacts) == 21, "Missing stock survey contacts")
			memory(b)
		if command == "G33 X0 Y0 Z0.05":
			require(b.read(E+0x546+12*4, "i") == (7,), "Center edit did not add four steps")
		if command == "G33 R0":
			require(b.read(E+0x546, "25i") == (0,)*25, "Mesh not reset")
		if command == "G32 S2":
			require(len(b.contacts) == 3, "Missing plane measurements")
		if command == "G30":
			require(len(b.contacts) == 1, "G30 must request one measurement")
		if command == "G1 X12 Y-7 Z20 F4500":
			require(b.queue and all(unpack_from("<I", move, 0x180)[0] > 0 for move in b.queue),
				"No acceleration after reload")
		total += len(b.segments)
		contacts += len(b.contacts)
	require(not b.counts, "Unexpected redirection with the stock application absent")
	if raw is not None:
		require(group[1].linked == b.linked, "Different C paths", group[1].linked-b.linked, b.linked-group[1].linked)
	require(all(b.linked[key] >= n for key, n in counts.items()), "Missing linked entry")
	require(total > 0 and queued > 0 and all(b.linked["q5_" + name] for name in (
		"ascii_command", "derive_config", "store_probe_defaults", "settings_store", "settings_load", "m206_update",
		"update_kinematics", "select_extruder", "report_position", "factory_reset",
		"dispatch_g", "survey_entry", "survey", "probe_measure", "probe_result",
		"delta_queue", "probe_move", "probe_plane", "g32_level",
		"mesh_list", "mesh_edit", "mesh_reset", "z_correction", "delta_towers", "plan_queue", "plan_ramps",
		"linear_move", "set_g92_offsets", "report_endstops", "apply_rotation", "undo_rotation")), b.linked)
	return dict(mode=mode, commands=len(tests), segments=total,
		contacts=contacts, queued=queued, redirected=dict(sorted(counts.items())), linked=dict(sorted(b.linked.items())))


def verify(raw, sections, entries, imports, offsets, update=False):
	evidence = Evidence()
	args = raw, sections, entries, imports, offsets
	cases = startup(*args, evidence)
	for single in (False, True):
		extruder_origin(*args, single)
	flows = [drive(*args, single, evidence) for single in (False, True)]
	evidence.check(update, raw is not None)
	return cases, flows
