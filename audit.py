# /// script
# requires-python = ">=3.11"
# dependencies = ["pyelftools==0.32", "capstone==5.0.6", "unicorn==2.1.4"]
# ///
"""Audit the local community image separately from its linker and manifest."""
import argparse
import io
import json
from pathlib import Path
import struct

from elftools.elf.elffile import ELFFile
import unicorn as un
from unicorn import arm_const as reg
from atlas import analyze, word
from community_test import IMAGE, RAM
from mesh_build import base, sha, source, stock
import mesh_test as q
from mesh_test import Machine, check, pack
from startup import TARGETS, reconstruct, untraced

# Independently reviewed physical file offsets. End addresses are exclusive.
SLOTS = {
	"list_call": (0x11c4c,0x11c50), "survey_error": (0x11c94,0x11c98),
	"level_error": (0x11ca0,0x11ca4),
	"latch_probe": (0x11b66,0x11b6a), "latch_level": (0x11c9c,0x11ca0),
	"skip_recovery_move": (0x29b58,0x29b5a), "stop_heaters": (0x29b84,0x29b86),
	"query_call": (0x139c8,0x139cc), "adjust": (0x195fc,0x1973e),
	"begin": (0x19742,0x19746), "reset_call": (0x198fa,0x19900),
	"checked_floor": (0x19900,0x19930), "frame": (0x19cd8,0x19cda),
	"probes": (0x19df6,0x19e2c), "hardware": (0x19e2c,0x19e7a),
	"failed_move": (0x19f94,0x19f96), "failed_frame": (0x19fc4,0x19fc6),
	"capture": (0x19ff0,0x1a43a), "normal_frame": (0x1a4a2,0x1a4a4),
	"select_map": (0x1a55a,0x1a55e), "point": (0x1a6a4,0x1a7e4),
	"legacy_list": (0x1a7f0,0x1aaaa), "menu_call": (0x25b8c,0x25b90),
	"about_call": (0x53d26,0x53d2a),
	"plane_a": (0x31c28,0x31c68), "plane_b": (0x31f50,0x31f8a),
	"plane_c": (0x3226c,0x322ac), "plane_d": (0x32ae0,0x32b20),
	"drop_4": (0x32782,0x32786), "plane_e": (0x32d94,0x32dd4),
	"plane_f": (0x33048,0x33088), "plane_g": (0x33300,0x33340),
	"drop_measure": (0x341ea,0x341ee),
	"logical": (0x73418,0x737a0),
}
CALLS = {0xb1d0,0xb938,0xc490,0xf480,0xf8c4,0x19cd4,0x1aaf0,0x1ac4c,
	0x1ac90,0x233ec,0x236a8,0x23714,0x24ec4,0x3404a,0x34d70}
BRANCHES = {0x11cbe,0x19e7a,0x19fb6,0x1a43a,0x1a55e,0x1a664,0x233ec,0x25b90,0x25baa,
	0x29b80,0x31c68,0x31f8a,0x322ac,0x32b20,0x32dd4,0x33088,0x33340}
RESUME = {0x11c50,0x11c98,0x139cc,0x19cda,0x19fc6,0x1a4a4,0x53d2a,
	0x11b6a,0x29b86,0x32786,0x341ee}
LIMIT = 0x737a0
PAGE = 2048
OUT = Path("build/community/audit.json")


def assemble(raw,elf_data):
	# Derive expected bytes directly from the ELF, without the patch recipe.
	elf = ELFFile(io.BytesIO(elf_data))
	check(elf["e_machine"]=="EM_ARM" and elf.little_endian and elf.elfclass==32)
	symbols = {s.name:s["st_value"] for s in elf.get_section_by_name(".symtab").iter_symbols() if s.name}
	expected = bytearray(raw)
	used = {}
	for sec in elf.iter_sections():
		if not sec["sh_flags"]&2 or not sec.data_size:
			continue
		name = sec.name.removeprefix(".")
		check(name in SLOTS and name not in used and sec["sh_type"]=="SHT_PROGBITS")
		check(not sec["sh_flags"]&1 and sec["sh_flags"]&4)
		lo,hi = SLOTS[name]
		end = lo+sec.data_size
		check(sec["sh_addr"]==lo+base and symbols[name]==(lo+base)|1 and end<=hi,name)
		if name=="logical":
			check(len(raw)==0x73412)
			expected.extend(b"\xff"*((end+7 & ~7)-len(raw)))
		check(end<=len(expected))
		expected[lo:end] = sec.data()
		used[name] = end
	check(used.keys()==SLOTS.keys())
	identity = symbols["identity"]
	label = b"FIRMWARE_NAME:Robin Q5-2.8-CFG-F103\0"
	check(expected[identity-base:identity-base+len(label)]==label)
	struct.pack_into("<I",expected,0x147c4,identity)
	check(raw[0x6926c:0x6927b]==b"VERSION: 2.0.7\0")
	expected[0x6926c:0x6927b] = b"VERSION: 2.8".ljust(15,b"\0")
	return bytes(expected),used,symbols


def match(raw,expected,actual):
	check(0x73412==len(raw)<len(actual)<=LIMIT and len(actual)%8==0,"image length")
	check(actual[:0x8000]==raw[:0x8000] and actual==expected,"image bytes")
	check((len(raw)-1)//PAGE==(len(actual)-1)//PAGE)
	check(base+len(actual)<=0x08080000)


def negative_controls(raw,expected,actual):
	# Changed vector, unchanged driver, replacement code, label, extension,
	# truncation and extra bytes must each cause a rejection.
	tests = [actual[:-8],actual+b"\xff"*8]
	for pos in (4,0xb938,0x19ff0,0x147c4,0x6926c,0x73418,len(actual)-1):
		altered = bytearray(actual)
		altered[pos] ^= 1
		tests.append(bytes(altered))
	for data in tests:
		try:
			match(raw,expected,data)
		except AssertionError:
			continue
		raise AssertionError("Corrupt image accepted")
	return len(tests)


def slot(pc):
	if pc is not None:
		return next((name for name,(lo,hi) in SLOTS.items() if lo<=pc<hi),None)


def check_graph(raw,candidate,used,symbols):
	before = analyze(raw,"F103")
	after = analyze(candidate,"F103")
	for key in ("initial_sp","vectors","commands","defaults"):
		check(before[key]==after[key],key)
	check(len(after["commands"])==105 and "conflict" not in after["coverage"])
	# Include the unused tails of the reserved routines. A reference into
	# one of these tails can otherwise enter the middle of a new instruction.
	starts = {lo for lo,hi in SLOTS.values()}
	for graph in (before,after):
		for b in graph["blocks"]:
			for kind,dest in b["edges"]:
				if not slot(b["site"]) and slot(dest):
					check(dest in starts,"entry into slot interior",b,kind,dest)
		for site,addr,value in graph["literals"]:
			if not slot(site):
				check(not slot(addr) and not slot(addr+3),"literal overwritten",site,addr)
				if slot((value-base)&~1):
					check(graph is after and (site,addr,value)==(0x139c0,0x147c4,symbols["identity"]))
			elif graph is after:
				check(slot(addr) and slot(addr)==slot(addr+3),"unreviewed literal",site,addr)
	for f in before["functions"]:
		if slot(f["entry"]):
			check(f["entry"] in starts,"stock function inside slot",f["entry"])
	for name,end in used.items():
		lo,hi = SLOTS[name]
		check(any(x<=lo<y and kind=="code" for x,y,kind in after["ranges"]),"unreached patch",name)
		if end<hi:
			check(not any(x<hi and y>end and kind!="unknown" for x,y,kind in after["ranges"]),
				"reachable tail",name)
	# Count natural fall-through in the middle of a block as well as explicit edges.
	exits = {"call":set(),"branch":set(),"next":set()}
	indirect = {}
	for b in after["blocks"]:
		for name,(lo,hi) in SLOTS.items():
			if b["start"]<hi<b["end"] and not slot(hi):
				exits["next"].add(hi)
		origin = slot(b["site"])
		if not origin:
			continue
		for kind,dest in b["edges"]:
			if dest is None:
				if kind!="return":
					check(kind=="call" and origin in ("point","legacy_list"))
					check(candidate[b["site"]:b["site"]+2]==b"\xd8\x47","expected blx r11")
					indirect[b["site"]] = "sample9" if origin=="point" else "sample_at"
			elif not slot(dest):
				exits[kind].add(dest)
	check(exits==dict(call=CALLS,branch=BRANCHES,next=RESUME),exits)
	check(len(indirect)==8)
	# These two even words repeat in a bitmap-like area. They cannot be
	# Thumb function pointers. No reachable literal load uses either word.
	refs = []
	for off in range(0x8000,len(raw)-3,2):
		value = word(raw,off)
		if base<=value<base+LIMIT and not slot(off) and slot((value-base)&~1):
			refs.append((off,value))
	check(refs==[(0x640e0,0x08021002),(0x645c6,0x08021002)],refs)
	check(not any(addr in (0x640e0,0x645c6) for _,addr,_ in before["literals"]))
	return dict(stock_functions=len(before["functions"]),patched_functions=len(after["functions"]),
		commands=len(after["commands"]),outbound={k:sorted(v) for k,v in exits.items()},
		even_word_matches=refs,indirect=indirect)


def check_indirect(calls,symbols):
	seen = set()
	for grid9 in (False,True):
		legacy = Machine(source[0])
		legacy.m.mem_write(RAM,pack("81h",*range(-40,41)))
		check(legacy.call("storemap",RAM))
		m = Machine(IMAGE,legacy.nv if grid9 else q.ZERO)
		if not grid9:
			m.m.mem_write(RAM,pack("81h",*range(-40,41)))
			check(m.call("storemap",RAM,25))
		def observe(cpu,pc,size,user):
			name = calls[pc-base]
			check(name==("sample9" if grid9 else "sample_at"))
			check(cpu.reg_read(reg.UC_ARM_REG_R11)==symbols[name])
			check(cpu.reg_read(reg.UC_ARM_REG_R0)<81)
			seen.add(pc-base)
		for site in calls:
			m.m.hook_add(un.UC_HOOK_CODE,observe,None,base+site,base+site)
		for x,y in [(0,0),(-7167,-33),(7600,0),(0,7600)]:
			m.z(x,y,16)
	check(seen==set(calls),"indirect calls missing",seen)


def verify(directory):
	q.MODE = 0x2000a44c
	raw = stock(directory,source[0])
	actual = Path(IMAGE[3]+".candidate").read_bytes()
	elf = Path(IMAGE[3]+".elf").read_bytes()
	expected,used,symbols = assemble(raw,elf)
	match(raw,expected,actual)
	rejections = negative_controls(raw,expected,actual)
	control = check_graph(raw,actual,used,symbols)
	check_indirect(control["indirect"],symbols)
	target = TARGETS["F103"]
	stock_ram,_ = reconstruct(raw,target)
	check(untraced(actual,target)==stock_ram,"initial RAM changed")
	changed = [i for i,(a,b) in enumerate(zip(raw,actual)) if a!=b]
	pages = sorted({base+(i//PAGE)*PAGE for i in [*changed,*range(len(raw),len(actual))]})
	report = dict(image=sha(actual),elf=sha(elf),stock=sha(raw),bytes=len(actual),changed=len(changed),
		appended=len(actual)-len(raw),pages=pages,next_address=base+len(actual),rejected_controls=rejections,
		startup_ram=sha(stock_ram),graph=control,slots={n:[lo,used[n],hi] for n,(lo,hi) in SLOTS.items()})
	OUT.parent.mkdir(exist_ok=True,parents=True)
	OUT.write_text(json.dumps(report,indent="\t")+"\n",encoding="utf-8")
	print("PASS independent reassembly,",len(changed),"changed bytes,",len(pages),
		"affected pages, no extra flash page,",rejections,"rejected images")
	print("PASS unchanged startup RAM and selectors, direct transfers and 8 indirect calls")


if __name__=="__main__":
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("directory",type=Path)
	verify(parser.parse_args().directory)
