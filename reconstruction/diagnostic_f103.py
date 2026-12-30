# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Build the offline OpenQ5 F103 diagnostic. Never read or install a vendor image."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from struct import unpack_from
import sys

from elftools.elf.elffile import ELFFile

import build

SOURCE = Path("diagnostic/f103")
OUT = Path("build/diagnostic-f103/diag-02-tools")
STEM = "OpenQ5-F103-DIAG-02-TOOLS-UNVERIFIED"
ORIGIN, TEXT, LIMIT = 0x08007000, 0x0800f000, 0x0807a800
RAM, STACK = 0x20000000, 0x2000f690
RESERVED = {7, 8, 9, 10, 13}
UNITS = ("entry.S", "board.c", "sensors.c", "monitor.c", "panel.c", "touch.c", "card.c", "volume.c")
INPUTS = (*(SOURCE/name for name in (*UNITS, "diagnostic.h", "diagnostic.ld")),
	Path("src/independent/home_font.h"))


def check(ok, *message):
	if not ok:
		raise ValueError(*message)


def digest(data):
	return sha256(data).hexdigest()


def compile_arm():
	OUT.mkdir(parents=True, exist_ok=True)
	objects = []
	for name in UNITS:
		src = SOURCE/name
		obj = OUT/(src.stem+".o")
		flags = build.FLAGS[:4] if name.endswith(".S") else (*build.FLAGS,
			# Keep every callable entry aligned, including compiler-generated fragments.
			"-mllvm", "-enable-machine-outliner=never",
			"-mno-unaligned-access", "-ffunction-sections", "-fdata-sections", "-fstack-usage")
		build.zig("clang", *flags, "-c", src, "-o", obj)
		objects.append(obj)
	build.zig("ld.lld", "--fatal-warnings", "--gc-sections", "--no-undefined",
		"-T", SOURCE/"diagnostic.ld", "-Map="+str(OUT/(STEM+".map")),
		"-o", OUT/(STEM+".elf"), *objects)
	return (OUT/(STEM+".elf")).read_bytes()


def inspect(data):
	elf = ELFFile(BytesIO(data))
	check(elf.elfclass == 32 and elf.little_endian and elf["e_machine"] == "EM_ARM"
		and elf["e_type"] == "ET_EXEC", "Expected an ARM executable")
	symbols = build.symbols(elf)
	for s in elf.get_section_by_name(".symtab").iter_symbols():
		check(not s.name or s["st_shndx"] != "SHN_UNDEF", "Missing symbol", s.name)
		if s["st_info"]["type"] == "STT_FUNC":
			check(TEXT <= s["st_value"] < symbols["__image_end"] and s["st_value"] & 1,
				"Unexpected function", s.name)
	check(symbols["diag_vectors"] == ORIGIN and symbols["__stack_top"] == STACK,
		"Wrong vector base or stack")
	check(elf["e_entry"] == symbols["diag_reset"], "Wrong ELF entry")
	check(RAM == symbols["__bss_start"] <= symbols["__bss_end"] <= symbols["__stack_limit"]
		== STACK-8192, "RAM layout")
	end = symbols["__image_end"]
	check(TEXT < end <= LIMIT, "Application size")
	raw = bytearray(b"\xff")*(end-ORIGIN)
	sections = {}
	for section in elf.iter_sections():
		if not (section["sh_flags"] & 2) or not section.data_size:
			continue
		addr = section["sh_addr"]
		stop = addr+section.data_size
		name = section.name
		check(name not in sections, "Repeated section", name)
		sections[name] = {"start": hex(addr), "bytes": section.data_size}
		if name == ".bss":
			check(section["sh_type"] == "SHT_NOBITS" and addr == RAM and stop == symbols["__bss_end"]
				and section["sh_flags"] & 7 == 3, "BSS layout")
			continue
		check(name in (".vectors", ".text", ".rodata") and not section["sh_flags"] & 1, "Unexpected load", name)
		if name == ".vectors":
			check(addr == ORIGIN and stop == ORIGIN+304, "Vector length")
		else:
			check(TEXT <= addr < stop <= end and bool(section["sh_flags"] & 4) == (name == ".text"),
				"Code or constant layout", name)
		raw[addr-ORIGIN:stop-ORIGIN] = section.data()
	check(set(sections) == {".vectors", ".text", ".rodata", ".bss"}, "Missing sections", sections)
	check(sections[".text"]["start"] == hex(TEXT), "Unexpected code base")
	# Check both loader views. A raw section export cannot reveal an
	# extra PT_LOAD for ELF headers below the application boundary.
	permissions = {".vectors": 4, ".text": 5, ".rodata": 4, ".bss": 6}
	remaining = {int(info["start"], 16): name for name, info in sections.items()}
	check(len(remaining) == 4 and elf.num_segments() == 4, "Unexpected load count")
	for segment in elf.iter_segments():
		addr = segment["p_paddr"]
		check(segment["p_type"] == "PT_LOAD" and segment["p_vaddr"] == addr and addr in remaining,
			"Unexpected load address", hex(addr))
		name = remaining.pop(addr)
		size = sections[name]["bytes"]
		check(segment["p_flags"] == permissions[name] and segment["p_memsz"] == size,
			"Unexpected segment", name)
		if name == ".bss":
			check(not segment["p_filesz"], "Nonempty RAM load")
		else:
			check(segment["p_filesz"] == size and segment.data() == raw[addr-ORIGIN:addr-ORIGIN+size],
				"ELF and binary payloads differ", name)
	check(not remaining, "Unmapped sections", remaining)
	vectors = unpack_from("<76I", raw)
	for slot, address in enumerate(vectors):
		want = STACK if slot == 0 else symbols["diag_reset"] if slot == 1 else (
			0 if slot in RESERVED else symbols["diag_fault"])
		check(address == want, "Vector mismatch", slot)
	check(raw[304:TEXT-ORIGIN] == b"\xff"*(TEXT-ORIGIN-304), "Gap is not empty")
	return bytes(raw), symbols, sections


def main():
	check(len(sys.argv) == 1, "Run from the repository root without arguments")
	elf = compile_arm()
	raw, symbols, sections = inspect(elf)
	report = {
		"status": "UNVERIFIED OFFLINE ONLY. Do not install.",
		"format": "Plain application bytes. No bootloader or vendor update wrapper.",
		"target": "OpenQ5 F103 DIAG-02 TOOLS, Robin Nano V1.2 STM32F103VE",
		"base": hex(ORIGIN), "bytes": len(raw), "vectors": 76,
		"reset": hex(symbols["diag_reset"]), "fault": hex(symbols["diag_fault"]),
		"stack_top": hex(STACK), "sections": sections,
		"sha256": {ext: digest(data) for ext, data in (
			("bin", raw), ("elf", elf), ("map", (OUT/(STEM+".map")).read_bytes()))},
		"sources": {path.as_posix(): digest(path.read_bytes()) for path in INPUTS},
	}
	(OUT/(STEM+".bin")).write_bytes(raw)
	(OUT/(STEM+".json")).write_text(json.dumps(report, indent="\t")+"\n", encoding="utf-8", newline="\n")
	check((OUT/(STEM+".bin")).read_bytes() == raw, "Output mismatch")
	print("PASS offline diagnostic layout", report["base"], len(raw), "bytes", sections)
	print(STEM+".bin", report["sha256"]["bin"])


if __name__ == "__main__":
	main()
