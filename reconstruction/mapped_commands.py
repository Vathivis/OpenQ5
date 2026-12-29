"""Run mapped Q5 command callers with the compiled OpenQ5 ARM services."""
from collections import Counter
import csv
from io import BytesIO
from pathlib import Path

from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB
from elftools.elf.elffile import ELFFile
import unicorn as uc
from unicorn import arm_const as arm

import build
from dispatch_m_test import NAME, SITES
from machine import FLASH, REGS, require
from sd_files import FILE
from sd_main_loop import WRITING
from sd_scan import PENDING, SLOT

FIRST = 0x8000
ADAPTERS = build.IMPORTS-0x2000
CALLERS = ("q5_main_loop", "q5_drain_commands")
CODES = {site: num for num, site in SITES.items()}
ROUTES = {
	0x10478: "poll", 0x28ed2: "retry",
	0x105fa: "main_write", 0x10602: "main_end",
	0x10ac4: "drain_write", 0x10990: "drain_end",
	**{site: f"m{num}" for site, num in CODES.items()},
}
# Each of these branches joins a BL continuation without calling that BL.
JOINS = {0x105fe: 0x10602, 0x10ac8: 0x10990, 0x28e6e: 0x28ed2}


def adapters(executable):
	elf = ELFFile(BytesIO((build.OUT/executable).read_bytes()))
	resume = build.symbols(elf)["openq5_resume"]
	require(resume & 1 and build.CODE < resume < ADAPTERS)
	source = Path(__file__).with_suffix(".c")
	obj, target = build.OUT/"mapped_commands.o", build.OUT/"mapped_commands.elf"
	build.zig("clang", *build.FLAGS, "-I", build.SRC, "-c", source, "-o", obj)
	build.zig("ld.lld", "--fatal-warnings", "--entry=mapped_poll", f"-Ttext={ADAPTERS:#x}",
		f"--defsym=openq5_resume={resume:#x}", obj, "-o", target)
	test = ELFFile(BytesIO(target.read_bytes()))
	names = {k[7:]: v & ~1 for k, v in build.symbols(test).items() if k.startswith("mapped_")}
	text = test.get_section_by_name(".text")
	require(set(names) == set(ROUTES.values()) and text["sh_addr"] == ADAPTERS and len(text.data()) < 4096)
	require(not any(s.name and s["st_shndx"] == "SHN_UNDEF"
		for s in test.get_section_by_name(".symtab").iter_symbols()))
	return text.data(), names


def registers(cpu):
	return tuple(cpu.reg_read(r) for r in (*REGS[4:12], arm.UC_ARM_REG_SP))


def redirect(u, pc, width, address):
	u.reg_write(arm.UC_ARM_REG_PC, address | 1)


def join(u, pc, width, b):
	if pc-FLASH != 0x28e6e or u.reg_read(arm.UC_ARM_REG_APSR) & (1 << 30):
		require(b.local_join is None)
		b.local_join = JOINS[pc-FLASH]


class MappedCommands:
	"""Use the validated baseline and q5_ offsets with a SERVICE_MAIN board."""
	def __init__(self, raw, offsets, executable="application_services.elf"):
		self.body = raw[FIRST:]
		self.stock = {name: FLASH+off for name, off in offsets.items() if off >= FIRST}
		self.returns, self.joins, self.redirects = Counter(), Counter(), Counter()
		thumb = Cs(CS_ARCH_ARM, CS_MODE_MCLASS | CS_MODE_THUMB)
		with Path("docs/F103-qqs-services.csv").open(newline="", encoding="utf-8-sig") as stream:
			targets = {int(r["Q5 site"], 0): int(r["Common target"], 0)
				for r in csv.DictReader(stream) if r["Kind"] == "direct"}
		require(len(ROUTES) == 16)
		for site in ROUTES:
			i = site-FIRST
			require(i >= 0 and targets[site] < FIRST)
			op, = thumb.disasm_lite(self.body[i:i+4], site)
			require(op == (site, 4, "bl", f"#{targets[site]:#x}"), op)
		for origin, site in JOINS.items():
			i = origin-FIRST
			op, = thumb.disasm_lite(self.body[i:i+2], origin)
			require(op == (origin, 2, "beq" if origin == 0x28e6e else "b", f"#{site+4:#x}"), op)
		self.code, self.gates = adapters(executable)

	def invoke(self, u, pc, width, b):
		site = pc-FLASH
		require(width == 4 and u.reg_read(REGS[0]) == FILE)
		if site in CODES:
			code = CODES[site]
			require(b.m.read(PENDING, 1) and u.reg_read(REGS[7]) == SLOT and b.m.read(SLOT+6, 2) == code)
			path = u.reg_read(REGS[1])
			if code in (23, 28, 30, 32):
				require(path == b.m.read(SLOT+84))
			if code == 23:
				require(u.reg_read(REGS[2]) == 0 and b.m.string(path) == b.m.string(NAME))
			if code == 25:
				require(path == 0)
		elif site in (0x105fa, 0x10602, 0x10ac4, 0x10990):
			require(b.m.read(PENDING, 1) and b.m.read(WRITING, 1))
			require(u.reg_read(REGS[7 if site in (0x105fa, 0x10602) else 4]) == SLOT)
			end = bool(b.m.read(SLOT, 2) & 2) and b.m.read(SLOT+6, 2) == 29
			require(end == (site in (0x10602, 0x10990)) and (end or u.reg_read(REGS[1]) == SLOT))
		b.call_frames.append((site, registers(u)))
		# LR and PC only. The C adapter receives the original R0-R3.
		u.reg_write(arm.UC_ARM_REG_LR, (pc+4) | 1)
		redirect(u, pc, width, self.gates[ROUTES[site]])

	def returned(self, u, pc, width, b):
		site = pc-FLASH-4
		if b.local_join is not None:
			require(b.local_join == site)
			b.local_join = None
			self.joins[site] += 1
			return
		require(b.call_frames and b.call_frames.pop() == (site, registers(u)), hex(site))
		require(u.reg_read(REGS[0]) == 1, hex(site))
		self.returns[site] += 1

	def linked(self, u, pc, width, data):
		name, address = data
		self.redirects[name] += 1
		redirect(u, pc, width, address)

	def attach(self, b, callers=CALLERS, linked=()):
		"""Call before reset. Use a private copy of b.entries for the drain observer."""
		u = b.u
		u.mem_map(FLASH+FIRST, (len(self.body)+4095) & ~4095, uc.UC_PROT_READ | uc.UC_PROT_EXEC)
		u.mem_write(FLASH+FIRST, self.body)
		u.mem_map(ADAPTERS, 4096, uc.UC_PROT_READ | uc.UC_PROT_EXEC)
		u.mem_write(ADAPTERS, self.code)
		b.call_frames, b.local_join = [], None
		for site in ROUTES:
			b.at(FLASH+site, self.invoke, b)
			b.at(FLASH+site+4, self.returned, b)
		# Register joins after the returns. Two share a PC with a return.
		for origin in JOINS:
			b.at(FLASH+origin, join, b)
		devices = (*b.devices, "sd_init", "sd_read_blocks", "sd_write_blocks", "tick_count")
		targets = set(linked).union("q5_"+n for n in devices)
		require(targets.isdisjoint(callers))
		for name in callers:
			b.at(b.entries[name], redirect, self.stock[name])
		for name in sorted(targets):
			b.at(self.stock[name], self.linked, (name, b.entries[name]))
		return self.stock
