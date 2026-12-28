"""Use two independent Cortex-M3 machines for each comparison."""
from collections import Counter, deque
from contextlib import contextmanager

import unicorn as uc
from unicorn import arm_const as arm

from build import IMPORTS

FLASH = 0x08007000
SRAM = 0x20000000
SP = SRAM + 0xff00
EXIT = IMPORTS + 0xff0
DATA = 0xf000
REGS = [getattr(arm, "UC_ARM_REG_R" + str(i)) for i in range(13)]


def require(condition, *details):
	if not condition:
		raise AssertionError(*details)


def difference(left, right):
	for i, (a, b) in enumerate(zip(left, right)):
		if a != b:
			return i, a, b
	return min(len(left), len(right)), len(left), len(right)


class Machine:
	def __init__(self, sections, calls):
		self.cpu = u = uc.Uc(uc.UC_ARCH_ARM, uc.UC_MODE_THUMB | uc.UC_MODE_MCLASS)
		u.ctl_set_cpu_model(arm.UC_CPU_ARM_CORTEX_M3)
		u.mem_map(SRAM, 0x10000, uc.UC_PROT_READ | uc.UC_PROT_WRITE)
		self.events = []
		self.boundary_hits = Counter()
		self.banks = {}
		self.inputs = {}
		for start, size in [(0x40000000, 0x24000), (0x42000000, 0x241000), (0xe000e000, 0x1000)]:
			# A Unicorn 2.1.4 read hook on a predicated LDR can change its
			# result at 0x2ab3a. Map the registers as devices instead.
			self.banks[start] = bytearray(size)
			u.mmio_map(start, size, self.port_read, start, self.port_write, start)
		first = min(sections)
		limit = max(a + len(data) for a, data in sections.items())
		u.mem_map(first, (limit-first+4095) & ~4095, uc.UC_PROT_READ | uc.UC_PROT_EXEC)
		for address, data in sections.items():
			u.mem_write(address, data)
		u.mem_map(IMPORTS, 4096, uc.UC_PROT_READ | uc.UC_PROT_EXEC)
		for name, address in calls.items():
			u.hook_add(uc.UC_HOOK_CODE, self.service, name, address, address)
		self.handlers = {}
		self.initial = u.context_save()

	def port_read(self, cpu, offset, size, start):
		if start + offset in self.inputs:
			value = self.inputs[start + offset].popleft()
		else:
			value = int.from_bytes(self.banks[start][offset:offset+size], "little")
		self.events.append(("read", start + offset, size, value))
		return value

	def port_write(self, cpu, offset, size, value, start):
		self.banks[start][offset:offset+size] = value.to_bytes(size, "little")
		self.events.append(("write", start + offset, size, value))

	def trace_writes(self, start, size):
		return self.cpu.hook_add(uc.UC_HOOK_MEM_WRITE, self.access, None, start, start + size - 1)

	def access(self, cpu, kind, address, size, value, user):
		self.events.append(("write", address, size, value & ((1 << (size*8))-1)))

	def service(self, cpu, pc, size, name):
		if name not in self.handlers:
			raise AssertionError("Unexpected external call", name)
		args = [cpu.reg_read(r) for r in REGS[:4]]
		result = self.handlers[name](self, *args)
		if result is not None:
			cpu.reg_write(REGS[0], result)
		cpu.reg_write(arm.UC_ARM_REG_PC, cpu.reg_read(arm.UC_ARM_REG_LR))

	def write(self, address, value, size=4):
		self.cpu.mem_write(address, value if isinstance(value, bytes) else value.to_bytes(size, "little"))

	def feed(self, address, values):
		self.inputs[address] = deque(values)

	def read(self, address, size=4):
		return int.from_bytes(self.cpu.mem_read(address, size), "little")

	def string(self, address):
		out = bytearray()
		while self.read(address + len(out), 1):
			require(len(out) < 4096, "Unterminated string")
			out.append(self.read(address + len(out), 1))
		return bytes(out)

	def run(self, entry, args, registers, results, limit, masked):
		u = self.cpu
		u.context_restore(self.initial)
		u.reg_write(arm.UC_ARM_REG_PRIMASK, masked)
		self.events.clear()
		u.reg_write(arm.UC_ARM_REG_SP, SP)
		u.reg_write(arm.UC_ARM_REG_LR, EXIT | 1)
		for reg, value in zip(REGS, registers):
			u.reg_write(reg, value)
		for reg, value in zip(REGS[:4], args):
			u.reg_write(reg, value & 0xffffffff)
		for i, value in enumerate(args[4:]):
			self.write(SP+4*i, value & 0xffffffff)
		try:
			u.emu_start(entry | 1, EXIT, count=limit)
		except uc.UcError as error:
			raise AssertionError(f"Fault at {u.reg_read(arm.UC_ARM_REG_PC):#x}") from error
		require(u.reg_read(arm.UC_ARM_REG_PC) == EXIT, "Function did not return", hex(entry))
		require(u.reg_read(arm.UC_ARM_REG_SP) == SP, "Stack pointer changed")
		require(not any(self.inputs.values()), "Missing register reads", self.inputs)
		self.inputs.clear()
		require([u.reg_read(r) for r in REGS[4:12]] == registers[4:12], "Callee-saved registers")
		return tuple(u.reg_read(reg) for reg in REGS[:results])


class Comparison:
	def __init__(self, raw, index, sections, entries, imports):
		self.offsets = {"q5_" + f["name"]: f["entry"] for f in index["functions"] if f["name"]}
		require(not (entries.keys() - self.offsets.keys()), "Unknown rewrite", entries.keys() - self.offsets.keys())
		self.entries = entries
		self.counts = Counter()
		# Do not map the opaque prefix. No original code or data is mapped in the rewrite machine.
		self.original = Machine({FLASH+0x8000: raw[0x8000:]}, {k: FLASH+self.offsets[k] for k in imports})
		self.rewrite = Machine(sections, imports)
		self.machines = self.original, self.rewrite
		self.reset()

	def reset(self, ram=bytes(65536)):
		require(len(ram) == 65536)
		for m in self.machines:
			m.write(SRAM, ram)
			m.handlers.clear()
			for bank in m.banks.values():
				bank[:] = bytes(len(bank))

	def write(self, address, value, size=4):
		for m in self.machines:
			m.write(address, value, size)

	def mock(self, name, handler):
		for m in self.machines:
			m.handlers["q5_" + name] = handler

	@contextmanager
	def intercept(self, *names):
		"""Retain the same service boundary when a dependency also has a C implementation."""
		hooks = []
		try:
			for name in names:
				key = "q5_" + name
				if key in self.entries:
					for m, pc in zip(self.machines, (FLASH + self.offsets[key], self.entries[key])):
						hooks.append((m, m.cpu.hook_add(uc.UC_HOOK_CODE, m.service, key, pc, pc)))
			# With no imports, a service can already have a translated block
			# from a previous test that ran before the first code hook.
			for m in self.machines:
				m.cpu.ctl_flush_tb()
			yield
		finally:
			for m, hook in hooks:
				m.cpu.hook_del(hook)
			for m in self.machines:
				m.cpu.ctl_flush_tb()
				for name in names:
					m.handlers.pop("q5_" + name, None)

	def feed(self, address, values):
		values = tuple(values)
		for m in self.machines:
			m.feed(address, values)

	def call(self, name, *args, results=0, limit=200000, masked=0, static_base=None):
		key = "q5_" + name
		offset = self.offsets[key]
		registers = [0x94600000 + i*0x41 + (self.counts[key] & 63) for i in range(13)]
		if static_base is not None:
			registers[9] = static_base
		a, b = self.machines
		try:
			expected = a.run(FLASH + offset, args, registers, results, limit, masked)
			actual = b.run(self.entries[key], args, registers, results, limit, masked)
			require(actual == expected, "Return value", expected, actual)
			require(a.cpu.reg_read(arm.UC_ARM_REG_PRIMASK) == b.cpu.reg_read(arm.UC_ARM_REG_PRIMASK),
				"Interrupt mask")
			if a.events != b.events:
				raise AssertionError("Transaction", *difference(a.events, b.events))
			before, after = (m.cpu.mem_read(SRAM, DATA) for m in self.machines)
			if before != after:
				i, old, new = difference(before, after)
				raise AssertionError("RAM difference", hex(SRAM+i), old, new)
		except Exception as error:
			raise AssertionError(name, hex(offset), self.counts[key], [hex(i) for i in args], error) from error
		self.counts[key] += 1
		return expected[0] if results == 1 else expected
