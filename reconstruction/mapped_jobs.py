"""Run a visible Q5 caller with compiled one-job services in an offline ARM test."""
from collections import Counter
from io import BytesIO

from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB
from elftools.elf.elffile import ELFFile
import unicorn as uc
from unicorn import arm_const as arm

import build
from board_link import CONFIG_FILE, PRINT_POLL, PRINT_SETUP
from machine import FLASH, REGS, require
from sd_files import FILE
from storage_replies import FATAL, MOUNT, NEXT, PAGE, PREVIOUS, REMOVE, RETRY, START

FIRST = 0x8000
# Only sites taking the job in R0 and ignoring the operation return.
JOBS = {
	CONFIG_FILE: (0x3f6f8, 0x16fc), PRINT_SETUP: (0x16ad4, 0x158), PRINT_POLL: (0x10478, 0x7bc),
	FATAL: (0x29b38, 0x6d2), RETRY: (0x28ed2, 0x7bc), PAGE: (0x4794c, 0x1578),
	NEXT: (0x46c02, 0x1578), PREVIOUS: (0x4711c, 0x1578), REMOVE: (0x4fc82, 0x178),
	MOUNT: (0x4fc8e, 0x158), START: (0x25a50, 0x198),
}


def hook(m, address, fn, context):
	m.cpu.hook_add(uc.UC_HOOK_CODE, fn, context, address, address)


def enter(u, pc, width, address):
	u.reg_write(arm.UC_ARM_REG_PC, address | 1)


class MappedJobs:
	"""Use the normal compiled reset. Supply verified Q5 raw bytes and file offsets."""
	def __init__(self, raw, offsets, executable="application_services.elf"):
		self.body = raw[FIRST:]
		self.stock = {key: FLASH+off for key, off in offsets.items() if off >= FIRST}
		elf = ELFFile(BytesIO((build.OUT/executable).read_bytes()))
		self.resume = build.symbols(elf)["openq5_resume"] & ~1
		require(build.CODE <= self.resume < build.IMPORTS)
		self.calls = Counter()
		thumb = Cs(CS_ARCH_ARM, CS_MODE_MCLASS | CS_MODE_THUMB)
		for pc, dst in JOBS.values():
			i = pc-FIRST
			require(i >= 0 and dst < FIRST)
			op, = thumb.disasm_lite(self.body[i:i+4], pc)
			require(op == (pc, 4, "bl", f"#{dst:#x}"), op)

	def invoke(self, u, pc, width, site):
		# Adapt BL(job) to openq5_resume(site, job). No supplied reply,
		# direct job edits or instruction fetch from the missing destination.
		job = u.reg_read(REGS[0])
		require(job == FILE and width == 4 and pc == FLASH+JOBS[site][0])
		self.calls[site] += 1
		u.reg_write(REGS[1], job)
		u.reg_write(REGS[0], site)
		u.reg_write(arm.UC_ARM_REG_LR, (pc+4) | 1)
		enter(u, pc, width, self.resume)

	def attach(self, m, entries, sites, *, callers=(), linked=()):
		# Install once, before the first call. Use full q5_ symbol names.
		# Only redirect functions whose calling conventions agree.
		require(set(callers).isdisjoint(linked))
		m.cpu.mem_map(FLASH+FIRST, (len(self.body)+4095) & ~4095, uc.UC_PROT_READ | uc.UC_PROT_EXEC)
		m.cpu.mem_write(FLASH+FIRST, self.body)
		for site in sites:
			hook(m, FLASH+JOBS[site][0], self.invoke, site)
		for name in callers:
			hook(m, entries[name], enter, self.stock[name])
		for name in linked:
			hook(m, self.stock[name], enter, entries[name])
