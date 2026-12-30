# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Build the resident Q5 updater and two address-specific diagnostic images."""
from io import BytesIO
from pathlib import Path
from struct import pack, unpack_from
import sys
import zlib

from elftools.elf.elffile import ELFFile

import build
from diagnostic_f103 import ORIGIN, RAM, RESERVED, SOURCE, STACK, TEXT, check, digest, inspect

USB = SOURCE/"usb"
OUT = Path("build/usb-f103")
SLOTS = {"A": 0x08012000, "B": 0x08046000}
SIZE, PREFIX, ABI, MAGIC = 0x34000, 512, 0x31513546, 0x31553551
COMMON = (SOURCE/"entry.S", USB/"image.S", USB/"slots.c", USB/"port.c", USB/"flash.c", USB/"protocol.c")
APP = tuple(SOURCE/n for n in ("sensors.c", "monitor.c", "panel.c", "touch.c", "card.c", "volume.c"))
INPUTS = (*COMMON, *APP, USB/"slot.ld", USB/"slots.h", SOURCE/"diagnostic.ld", SOURCE/"diagnostic.h",
	SOURCE/"board.c", Path("src/independent/home_font.h"))


def header(slot, data, sequence=1, state=0x35a5):
	main = pack("<6I", MAGIC, sequence, SLOTS[slot]+PREFIX, len(data), zlib.crc32(data), ABI)
	return main+pack("<IHH", zlib.crc32(main), state, 65535)


def unpack_slot(elf_bytes, name):
	base = SLOTS[name]+PREFIX
	elf = ELFFile(BytesIO(elf_bytes))
	syms = build.symbols(elf)
	end = syms["__image_end"]
	check(elf.elfclass == 32 and elf.little_endian and elf["e_machine"] == "EM_ARM"
		and elf["e_type"] == "ET_EXEC" and elf.num_segments() == 4, "ELF format")
	check(end <= SLOTS[name]+SIZE and end > base+512 and end % 4 == 0, "Application overflow")
	check(syms["diag_vectors"] == base and syms["diag_reset"] == base+513 == elf["e_entry"])
	check(syms["__stack_top"] == STACK and syms["__stack_limit"] == STACK-8192)
	check(syms["__bss_start"] == RAM < syms["__bss_end"] <= STACK-8192)
	for symbol in elf.get_section_by_name(".symtab").iter_symbols():
		check(not symbol.name or symbol["st_shndx"] != "SHN_UNDEF", "Undefined symbol", symbol.name)
		if symbol["st_info"]["type"] == "STT_FUNC":
			check(base+512 <= symbol["st_value"] < end and symbol["st_value"] & 1)
	raw = bytearray(b"\xff")*(end-base)
	expected = {".vectors": 4, ".text": 5, ".rodata": 4, ".bss": 6}
	check({s.name for s in elf.iter_sections() if s["sh_flags"] & 2 and s.data_size} == set(expected))
	next_addr = base
	for segment, (section, flags) in zip(elf.iter_segments(), expected.items(), strict=True):
		s = elf.get_section_by_name(section)
		start = s["sh_addr"]
		check(segment["p_type"] == "PT_LOAD" and segment["p_flags"] == flags)
		check(segment["p_paddr"] == segment["p_vaddr"] == start and segment["p_memsz"] == s.data_size)
		if section == ".bss":
			check(not segment["p_filesz"] and start == RAM and start+s.data_size == syms["__bss_end"])
			continue
		check(start == next_addr and start+s.data_size <= end and segment.data() == s.data())
		raw[start-base:start-base+s.data_size] = s.data()
		if section == ".vectors":
			check(s.data_size == 312)
			next_addr = base+512
		else:
			next_addr = start+s.data_size
	check(next_addr == end and unpack_from("<II", raw, 304) == (ABI, base))
	for i, word in enumerate(unpack_from("<76I", raw)):
		want = STACK if not i else syms["diag_reset"] if i == 1 else 0 if i in RESERVED else syms["diag_fault"]
		if i == 16+28 and "q5_tim2_irq" in syms:
			want = syms["q5_tim2_irq"]
		if i == 16+39 and "q5_usart3_irq" in syms:
			want = syms["q5_usart3_irq"]
		check(word == want, "Bad slot vector", name, i)
	return bytes(raw), syms


def compile_objects(role, sources):
	objects = []
	for path in sources:
		target = OUT/(role+"-"+path.stem+".o")
		flags = build.FLAGS[:4] if path.suffix == ".S" else (*build.FLAGS,
			"-mllvm", "-enable-machine-outliner=never", "-mno-unaligned-access",
			"-ffunction-sections", "-fdata-sections", "-fstack-usage")
		defines = ["-DQ5_MONITOR"] if role == "boot" else []
		build.zig("clang", *flags, *defines, "-c", path, "-o", target)
		objects.append(target)
	return objects


def link(role, objects):
	stem = OUT/role
	layout = ["-T", SOURCE/"diagnostic.ld"] if role == "boot" else [
		"--defsym=SLOT="+hex(SLOTS[role]), "-T", USB/"slot.ld"]
	build.zig("ld.lld", "--fatal-warnings", "--gc-sections", "--no-undefined", *layout,
		"-Map="+str(stem.with_suffix(".map")), "-o", stem.with_suffix(".elf"), *objects)
	return stem.with_suffix(".elf").read_bytes()


def images():
	boot, names, _ = inspect((OUT/"boot.elf").read_bytes())
	check(ORIGIN+len(boot) <= SLOTS["A"] and ORIGIN+len(boot) > TEXT)
	slots = {}
	for name in SLOTS:
		slots[name], symbols = unpack_slot((OUT/(name+".elf")).read_bytes(), name)
		names["__bss_end"] = max(names["__bss_end"], symbols["__bss_end"])
	check(slots["A"] != slots["B"])
	raw = boot.ljust(SLOTS["A"]-ORIGIN, b"\xff")+header("A", slots["A"]).ljust(PREFIX, b"\xff")+slots["A"]
	check(ORIGIN+len(raw) < SLOTS["B"] and raw[304:TEXT-ORIGIN] == b"\xff"*(TEXT-ORIGIN-304))
	return raw, slots, names


def compile_images():
	OUT.mkdir(parents=True, exist_ok=True)
	link("boot", compile_objects("boot", COMMON))
	objects = compile_objects("app", COMMON+APP)
	for name in SLOTS:
		link(name, objects)
	raw, slots, _ = images()
	print("Bootstrap", len(raw), digest(raw), "applications", {k: (len(v), digest(v)) for k, v in slots.items()}, flush=True)
	return raw, slots


if __name__ == "__main__":
	check(len(sys.argv) == 1)
	compile_images()
