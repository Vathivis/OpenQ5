# /// script
# requires-python = ">=3.11"
# dependencies = ["pyelftools==0.32", "unicorn==2.1.4"]
# ///
"""Replay the Q5-020check path and an archived GRID10 map entirely in RAM."""
import argparse
import json
import math
from pathlib import Path
import re

from unicorn import UC_HOOK_CODE
from unicorn import arm_const as reg
from community_test import IMAGE, RAM, positions, reference
from gcode_replay import NUMBER, SUPPORTED
import grid10
from leveling import Controller, OUT, listing
from mesh_build import base, sha
from mesh_test import D, LAST, ORIGIN, check, pack

CORNER = (-89.585,-0.410)
ARC = re.compile(rf"G3(?: +[XYZIJEF]{NUMBER})+")
MOVE = re.compile(rf"G1 X({NUMBER}) Y({NUMBER}) E({NUMBER})")


def select(path):
	# Delimit this slicer's motion program by comments. Record all skipped
	# commands so the report states exactly what was exercised.
	commands,skipped,arcs = [],[],[]
	started = layer = ended = on_arc = False
	for i,raw in enumerate(path.read_text(encoding="utf-8-sig").splitlines(),1):
		if raw==";STARTGCODE":
			started = True
		elif raw==";LAYER_CHANGE":
			check(started and not layer,"Expected a single layer")
			layer = True
		elif layer and raw==";TYPE:Custom":
			ended = True
			break
		cmd = raw.partition(";")[0].strip()
		if not cmd:
			continue
		if cmd.split()[0] in ("M201","M203","M205","M117","M107","M140","M190","M104","M109","M900") or (
				not started and cmd.startswith("M204 ")):
			skipped.append([i,cmd.split()[0]])
			continue
		keys = [arg[0] for arg in cmd.split()[1:]]
		check(started and cmd.isascii() and len(cmd)<=78 and len(keys)==len(set(keys)) and
			(SUPPORTED.fullmatch(cmd) or ARC.fullmatch(cmd) or cmd=="G28"),"Unsupported line",i,cmd)
		commands.append((i,cmd))
		m = MOVE.fullmatch(cmd)
		if m:
			x,y,e = map(float,m.groups())
			if x<0 and y<=0 and 88<=math.hypot(x,y)<=90 and e>0:
				if not on_arc:
					arcs.append([])
				arcs[-1].append((x,y))
				on_arc = True
				continue
		on_arc = False
	check(ended and len(arcs)==5 and all(len(run)==14 for run in arcs) and arcs[-1][0]==CORNER)
	check(sum(cmd=="G28" for _,cmd in commands)==1 and sum(bool(ARC.fullmatch(cmd)) for _,cmd in commands)==1)
	return commands,skipped,arcs


def coverage(arcs,n,edge):
	nodes = positions(n,edge)
	def distance(x,y):
		return min(math.hypot(x-i,y-j) for i,j in nodes)
	total = maximum = weighted = 0
	for run in arcs:
		for (x,y),(u,v) in zip(run,run[1:]):
			d = math.hypot(x-u,y-v)
			count = math.ceil(d*20)
			total += d
			for i in range(count):
				t = (i+0.5)/count
				dist = distance(x+(u-x)*t,y+(v-y)*t)
				maximum = max(maximum,dist)
				weighted += dist*d/count
	return dict(grid=n,rim=89 if edge else None,length_mm=total,corner_mm=distance(*CORNER),
		mean_mm=weighted/total,sampled_max_mm=maximum)


class Print(Controller):
	def observe(self,cpu,pc,size,offset):
		# Service calls on long G3 segments normally run background hardware.
		if offset in (0x27924,0x107b0):
			lr = cpu.reg_read(reg.UC_ARM_REG_LR)
			check(self.command.startswith("G3 ") and lr-base=={0x27924:0x207d1,0x107b0:0x207d7}[offset])
			self.service[offset] += 1
			cpu.reg_write(reg.UC_ARM_REG_PC,lr)
		else:
			super().observe(cpu,pc,size,offset)

	def load(self,saved,values,version):
		self.service = {0x27924:0,0x107b0:0}
		self.lookups = []
		self.cpu.mem_write(RAM,pack("100h",*values))
		check(self.m.call("storemap",RAM,*([10] if version==IMAGE else []))==1)
		if version==IMAGE:
			check("Q5 rim=89 grid=9" in self.dispatch("M115 S1"))
			check(self.reads)
		self.reads.clear()
		self.m.writes.clear()
		check(listing(self.dispatch("G33 L0"))==saved)
		def lookup(cpu,pc,size,arg):
			def signed(register):
				value = cpu.reg_read(register)
				return value if value<2**31 else value-2**32
			self.lookups.append((signed(reg.UC_ARM_REG_R0),signed(reg.UC_ARM_REG_R1)))
		pc = self.m.report["symbols"]["lookup10"]
		self.cpu.hook_add(UC_HOOK_CODE,lookup,None,pc,pc)
		return bytes(self.m.nv[ORIGIN:LAST])


def replay(commands,saved,single):
	nodes = positions(10,False)
	check(len(saved)==100 and set(saved)==set(nodes),"Expected one complete GRID10 map")
	values = [saved[nodes[j*10+i]] for j in range(9,-1,-1) for i in range(10)]
	old,new = [Print(b"grid=9\nrim=89",single,image=v) for v in (grid10.IMAGE,IMAGE)]
	slot = old.load(saved,values,grid10.IMAGE)
	check(new.load(saved,values,IMAGE)==slot)
	total = stripe = 0
	corner = None
	for line,cmd in commands:
		a,b = old.dispatch(cmd),new.dispatch(cmd)
		check(a==b and not any(s.startswith(("fatal:","Error:","Warning:")) for s in a),line,a,b)
		check(old.segments==new.segments and old.read(D+0x8c,"4i")==new.read(D+0x8c,"4i"),line,cmd)
		total += len(new.segments)
		if ARC.fullmatch(cmd):
			stripe = len(new.segments)
		if (match:=MOVE.fullmatch(cmd)) and tuple(map(float,match.groups()[:2]))==CORNER:
			corner = new.segments[-1][0]
			check(corner==(-7167,-33,16))
	check(total>stripe>0 and corner and old.service==new.service and min(new.service.values())>0)
	check(old.lookups==new.lookups and new.lookups)
	locations = sorted(set(new.lookups))
	for x,y in locations:
		check(new.m.call("lookup10",x,y)==reference(values,x,y,10,False),x,y)
	for c in (old,new):
		check(not c.reads and not c.m.writes and not c.m.probes and not c.contacts)
		check(bytes(c.m.nv[ORIGIN:LAST])==slot)
	return dict(math="float" if single else "integer",segments=total,stripe_segments=stripe,
		corner_steps=corner,corner_lookup_steps=reference(values,*corner[:2],10,False),
		lookups=len(old.lookups),distinct_checks=len(locations),service_calls=new.service,
		stack_bytes_written=max(new.depths.values()),image=new.m.report["output"],baseline=old.m.report["output"])


def verify(gcode,log):
	lines = log.read_text(encoding="utf-8-sig").splitlines()
	check("FIRMWARE_NAME:Robin Q5-2.6-GRID10-F103" in lines and "Z correction enabled" in lines)
	saved = listing(lines)
	commands,skipped,arcs = select(gcode)
	rows = [coverage(arcs,n,edge) for n in range(5,11) for edge in (False,True)]
	runs = [replay(commands,saved,single) for single in (False,True)]
	report = dict(gcode=sha(gcode.read_bytes()),log=sha(log.read_bytes()),commands=len(commands),
		skipped=skipped,coverage=rows,replays=runs)
	(OUT/"print.json").write_text(json.dumps(report,indent="\t")+"\n",encoding="utf-8")
	print("PASS GRID10 and CFG map, command responses and",sum(r["segments"] for r in runs),
		"matching segments in two arithmetic modes, 5 arcs and 12 layout comparisons")


if __name__=="__main__":
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("gcode",type=Path)
	parser.add_argument("log",type=Path)
	args = parser.parse_args()
	verify(args.gcode,args.log)
