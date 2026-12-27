# /// script
# requires-python = ">=3.11"
# dependencies = ["pyelftools==0.32", "unicorn==2.1.4"]
# ///
"""Reconstruct the stock startup RAM image locally. No printer connection."""
import argparse
import json
from pathlib import Path
import struct

import unicorn as u
from unicorn import arm_const as a
from mesh_build import base, f4base, sha, source, stock


TARGETS = {
	"F103": {
		"image": source[0],
		"base": base,
		"scatter": 0x72EF0,
		"after_data": 0x72F90,
		"bss_start": 0x200028B8,
		"bss_end": 0x2000CE8C,
		"cpu": a.UC_CPU_ARM_CORTEX_M3,
	},
	"F407": {
		"image": source[1],
		"base": f4base,
		"scatter": 0x554B8,
		"after_data": 0x5557C,
		"bss_start": 0x20000D4C,
		"bss_end": 0x2000CFF4,
		"cpu": a.UC_CPU_ARM_CORTEX_M4,
	},
}
RAM = 0x20000000
RAM_SIZE = 0x10000
FILL = 0xAA


def stock_image(archive, target):
	return stock(archive.parent, (archive.name, *target["image"][1:]))


def ranges(mask):
	result = []
	start = None
	for i, value in enumerate(mask):
		if value and start is None:
			start = i
		elif not value and start is not None:
			result.append([RAM + start, RAM + i])
			start = None
	if start is not None:
		result.append([RAM + start, RAM + len(mask)])
	return result


def reconstruct(raw, target):
	if sha(raw) != target["image"][1]:
		raise ValueError("Unrecognized firmware image")
	base = target["base"]
	sp = struct.unpack_from("<I", raw)[0]
	if not RAM <= sp <= RAM + RAM_SIZE:
		raise ValueError("Unexpected stack pointer")
	m = u.Uc(u.UC_ARCH_ARM, u.UC_MODE_THUMB | u.UC_MODE_MCLASS)
	m.ctl_set_cpu_model(target["cpu"])
	m.mem_map(0x08000000, 0x100000)
	m.mem_write(base, raw)
	m.mem_protect(0x08000000, 0x100000, u.UC_PROT_READ | u.UC_PROT_EXEC)
	if target["image"][3] == "F103":
		m.mem_protect(base, 0x8000, u.UC_PROT_READ)
	m.mem_map(RAM, RAM_SIZE)
	m.mem_write(RAM, bytes([FILL]) * RAM_SIZE)
	m.reg_write(a.UC_ARM_REG_SP, sp)
	m.reg_write(a.UC_ARM_REG_LR, 0x080FF001)
	static_end = target["bss_end"]
	written = bytearray(static_end - RAM)
	stopped = False

	def write(uc, access, addr, size, value, data):
		if RAM <= addr and addr + size <= static_end:
			written[addr - RAM:addr - RAM + size] = b"\x01" * size
		elif not (sp - 0x1000 <= addr and addr + size <= sp):
			raise ValueError(f"Unexpected write at {addr:#x}")

	def stop(uc, addr, size, data):
		nonlocal stopped
		stopped = True
		uc.emu_stop()

	m.hook_add(u.UC_HOOK_MEM_WRITE, write)
	end = base + target["after_data"]
	m.hook_add(u.UC_HOOK_CODE, stop, begin=end, end=end)
	m.emu_start(base + target["scatter"] + 1, 0x080FF000, count=5000000)
	if not stopped:
		raise ValueError("Scatter loading did not reach the next handler")
	ram = bytes(m.mem_read(RAM, static_end - RAM))
	bss = target["bss_start"] - RAM
	if ram[bss:] != bytes(len(ram) - bss) or not all(written[bss:]):
		raise ValueError("Zero initialization failed")
	if ram != untraced(raw, target):
		raise ValueError("Memory instrumentation changed the startup image")
	report = {
		"stock_sha256": sha(raw),
		"ram_base": RAM,
		"initial_sp": sp,
		"bss_start": target["bss_start"],
		"bss_end": static_end,
		"scatter_offset": target["scatter"],
		"stop_offset": target["after_data"],
		"fill": FILL,
		"written_ranges": ranges(written),
		"ram_sha256": sha(ram),
	}
	return ram, report


def untraced(raw, target):
	"""Control run with no instrumentation, also used to compare patched RAM."""
	cpu = u.Uc(u.UC_ARCH_ARM, u.UC_MODE_THUMB | u.UC_MODE_MCLASS)
	cpu.ctl_set_cpu_model(target["cpu"])
	origin = target["base"]
	first = 0x8000 if target["image"][3] == "F103" else 0
	cpu.mem_map(origin + first, 0x08080000 - origin - first, u.UC_PROT_READ | u.UC_PROT_EXEC)
	cpu.mem_write(origin + first, raw[first:])
	cpu.mem_map(RAM, RAM_SIZE)
	cpu.mem_write(RAM, bytes([FILL]) * RAM_SIZE)
	cpu.reg_write(a.UC_ARM_REG_SP, struct.unpack_from("<I", raw)[0])
	cpu.reg_write(a.UC_ARM_REG_LR, 0x080FF001)
	end = origin + target["after_data"]
	cpu.emu_start(origin + target["scatter"] + 1, end, count=5000000)
	if cpu.reg_read(a.UC_ARM_REG_PC) != end:
		raise ValueError("Control run did not finish")
	return bytes(cpu.mem_read(RAM, target["bss_end"] - RAM))


def main():
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("archive", type=Path, help="Local directory containing Q5.zip, or the ZIP file")
	parser.add_argument("--output", type=Path, default=Path("build/startup"))
	args = parser.parse_args()
	archive = args.archive / "Q5.zip" if args.archive.is_dir() else args.archive
	args.output.mkdir(parents=True, exist_ok=True)
	for name, target in TARGETS.items():
		ram, report = reconstruct(stock_image(archive, target), target)
		(args.output / (name + ".ram")).write_bytes(ram)
		(args.output / (name + ".json")).write_text(json.dumps(report, indent="\t") + "\n", encoding="utf-8")
		print(name, hex(len(ram)), report["ram_sha256"])


if __name__ == "__main__":
	main()
