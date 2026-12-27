# /// script
# requires-python = ">=3.11"
# dependencies = ["pyelftools==0.32", "capstone==5.0.6", "unicorn==2.1.4"]
# ///
"""Index F103 EEPROM call arguments. Exercise load, migration and the stock reset."""
import argparse
import json
from pathlib import Path
from unicorn import arm_const as reg
from atlas import analyze
from community_test import IMAGE, RAM
from leveling import Controller, OUT, SP, memory, listing
from mesh_build import base, sha, source, stock
import mesh_test as q
from mesh_test import E, LAST, ORIGIN, pack
from collections import defaultdict, Counter
from functools import lru_cache
from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB, CS_MODE_MCLASS
from mesh_test import check


def io_calls(raw,graph,read,write):
	"""Recover constant start addresses and lengths at stock NV call sites."""
	md = Cs(CS_ARCH_ARM,CS_MODE_THUMB|CS_MODE_MCLASS)
	blocks = graph["blocks"]
	incoming = defaultdict(set)
	first = {f["entry"] for f in graph["functions"]}
	for b in blocks:
		for kind,dest in b["edges"]:
			if kind!="call" and dest is not None:
				incoming[dest].add(b["site"])
	code = {}
	for b in blocks:
		start,end = b["start"],b["end"]
		prev = incoming[start] if start not in first else set()
		for pc,size,op,ops in md.disasm_lite(raw[start:end],start):
			code[pc] = (prev,op.removesuffix(".w"),ops)
			prev = {pc}
	constants = {pc:value for pc,_,value in graph["literals"]}

	@lru_cache(maxsize=None)
	def resolve(pc,reg,fuel=72):
		if not fuel or pc not in code:
			return None
		def parent(r):
			sites = code[pc][0]
			if not sites or len(sites)>5:
				return None
			values = {resolve(x,r,fuel-1) for x in sites}
			return values.pop() if len(values)==1 else None
		_,op,ops = code[pc]
		dst,_,src = ops.partition(", ")
		if op in ("bl","blx") and reg in ("r0","r1","r2","r3","ip"):
			return None
		if op.startswith(("pop","ldm")) and reg in ops:
			return None
		if dst!=reg or op.startswith(("str","cmp","tst","cmn","cb","push")):
			return parent(reg)
		if op in ("mov","movw","movs"):
			return int(src[1:],0) if src.startswith("#") else parent(src)
		if op=="ldr" and pc in constants:
			return constants[pc]
		if op in ("uxth","uxtb"):
			value = parent(src)
			return None if value is None else value&(65535 if op=="uxth" else 255)
		if op in ("adds","add","addw","subs","sub","subw"):
			src_reg,_,imm = src.rpartition(", ")
			if imm.startswith("#"):
				value = parent(src_reg or reg)
				if value is not None:
					return value+(1 if op.startswith("a") else -1)*int(imm[1:],0)
		return None
	# Evaluate argument registers immediately before each call. Exclude
	# fall-through into a different function and keep uncertain cases open.
	cases = []
	for fn in graph["functions"]:
		for pc,dest,kind in fn["calls"]:
			if dest not in (read,write):
				continue
			def arg(reg):
				options = {resolve(i,reg) for i in code[pc][0]}
				return options.pop() if len(options)==1 else None
			cases.append((fn["entry"],pc,"read" if dest==read else "write",arg("r0"),arg("r2")))
	return sorted(set(cases))


class Settings(Controller):

	def __init__(self,*args,**kwargs):
		self.observed = []
		super().__init__(*args,**kwargs)

	def nv_access(self,write,offset,buf,count):
		lr = self.cpu.reg_read(reg.UC_ARM_REG_LR)
		# The original Thumb BL sets the return bit after the four-byte instruction.
		self.observed.append((lr-base-5,"write" if write else "read",offset,count))
		super().nv_access(write,offset,buf,count)

	def install(self,data):
		self.m.nv[:]=data
		self.cpu.mem_write(E,bytes(data))
		self.m.writes.clear()
		self.observed.clear()
		self.events.clear()

	def config(self):
		# Run the stock EEPROM defaults stage only. Stop at the next call.
		self.cpu.mem_write(0x2000a22c,bytes(0x400))
		self.cpu.reg_write(reg.UC_ARM_REG_SP,SP)
		self.cpu.reg_write(reg.UC_ARM_REG_LR,q.END|1)
		self.cpu.emu_start(base+0x3f30b,base+0x3f6f8,count=4000000)
		check(self.cpu.reg_read(reg.UC_ARM_REG_PC)==base+0x3f6f8)


def examples(raw):
	c = Settings(b"grid=9\nrim=89")
	c.m.call(0x36660+0x7c)
	c.dispatch("M500")
	memory(c)
	check(c.m.nv[0]==1 and c.m.nv[0x69]==16)
	log = list(c.observed)
	c.cpu.mem_write(RAM,pack("81h",*range(-40,41)))
	check(c.m.call("storemap",RAM,25)==1)
	saved = listing(c.dispatch("G33 L0"))
	check(len(saved)==81)
	good = bytes(c.m.nv)
	stats = {}
	for name in ("valid","zero","erased","checksum","v12","factory","torn","defaults","reload"):
		c = Settings(None)
		data = bytearray(good)
		if name=="v12":
			data[0x69] = 12
			data[0x68] = (sum(data[:0x44c])-data[0x68])&255
		elif name=="checksum":
			data[0x68] ^= 1
		elif name in ("zero","erased"):
			data[:] = bytes([255 if name=="erased" else 0])*2048
		elif name=="torn":
			data[ORIGIN:ORIGIN+2] = pack("H",0xa10a)
		elif name=="reload":
			data[0x7fc:] = b"TSET"
		c.install(data)
		if name in ("defaults","reload"):
			c.config()
			check(c.m.nv[0x7fc:]==b"TSET" and c.cpu.mem_read(E,2048)==c.m.nv)
			check(len(c.m.writes)==(166 if name=="defaults" else 165))
		else:
			if name=="factory":
				check(c.dispatch("M502")==["SelectExtruder:0","FlowMultiply:100",
					"Info:Configuration reset to defaults."])
			else:
				c.m.call(0x36660+0x7c)
			memory(c)
			check(c.m.nv[0]==1 and c.m.nv[0x69]==16)
			check(not c.m.writes if name in ("valid","torn") else c.m.writes,name)
			if name in ("valid","v12","checksum","factory"):
				check(listing(c.dispatch("G33 L0"))==saved,name)
			if name=="torn":
				check(not c.m.call("valid") and c.m.call("ready"))
				check(c.dispatch("G33 L0")==["Q5: no valid map"])
		check(c.m.nv[ORIGIN:0x5aa]==data[ORIGIN:0x5aa],name)
		check(all(o+n<=ORIGIN or o>=0x5aa for o,n in c.m.writes),name)
		stats[name] = len(c.m.writes)
		log.extend(c.observed)
	# Exercise the four M206 types at known settings. These are examples,
	# not fixed addresses. The offset comes from the user's P argument.
	c = Settings(None)
	c.install(good)
	for cmd in ("M206 T0 P105 S16","M206 T1 P893 S20","M206 T2 P125 S0","M206 T3 P808 X18"):
		check("FlowMultiply:100" in c.dispatch(cmd))
		memory(c)
	check(listing(c.dispatch("G33 L0"))==saved and c.read(E+893,"h")== (20,))
	log.extend(c.observed)
	# Compare the original stock G33 on this exact same configuration.
	c = Settings(None)
	c.use_stock(raw)
	c.install(good)
	out = c.dispatch("G33")
	check(len(c.contacts)==21 and sum(s.startswith("G33 X") for s in out)==25)
	check(c.m.nv[ORIGIN:LAST]==good[ORIGIN:LAST])
	check(sorted(o for o,n in c.m.writes if o>=ORIGIN)==list(range(0x546,0x5aa,4)))
	log.extend(c.observed)
	return stats,log


def verify(directory):
	raw = stock(directory,source[0])
	graph = analyze(raw,"F103")
	cases = io_calls(raw,graph,0xf480,0xf8c4)
	stats,log = examples(raw)
	seen = defaultdict(set)
	for pc,op,i,n in log:
		seen[pc].add((op,i,n))
	check(len(cases)==len({p for _,p,_,_,_ in cases})==674)
	check(set(seen)<={p for _,p,_,_,_ in cases})
	rows = []
	for fn,pc,op,i,n in cases:
		check(n is not None and 1<=n<=256)
		# Reject a static inference if even one observed argument disagrees.
		observed = seen.get(pc,())
		check(i is not None or observed,"unexplained variable offset",pc)
		for action,offset,count in observed:
			check((op,n)==(action,count) and i in (None,offset),"argument mismatch",pc)
		offsets = [i] if i is not None else sorted({k for _,k,_ in observed})
		for pos in offsets:
			check(0<=pos<pos+n<=2048,pc,pos,n)
			if pos<LAST and pos+n>ORIGIN:
				check(op=="read" and pc in (0x229be,0x229ce) and n==256,"map overlap",pc,pos)
		rows.append(dict(function=fn,site=pc,action=op,constant_offset=i,bytes=n,
			observed=sorted({k for _,k,_ in observed})))
	report = dict(stock=sha(raw),image=sha(Path(IMAGE[3]+".candidate").read_bytes()),
		scenarios=stats,sites=len(rows),constant_offsets=sum(r["constant_offset"] is not None for r in rows),
		observed_sites=len(seen),actions=dict(Counter(r["action"] for r in rows)),calls=rows)
	OUT.mkdir(parents=True,exist_ok=True)
	(OUT/"settings.json").write_text(json.dumps(report,indent="\t")+"\n",encoding="utf-8")
	print("PASS",len(rows),"stock EEPROM sites,",report["constant_offsets"],"constant addresses,",
		len(seen),"sites observed, including all variable sites")
	print("PASS stock G33, M206 formats, settings initialization and version migration, M502, partial records")


if __name__=="__main__":
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("directory",type=Path)
	verify(parser.parse_args().directory)
