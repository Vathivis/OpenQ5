# /// script
# requires-python = ">=3.11"
# dependencies = ["pyelftools==0.32", "unicorn==2.1.4"]
# ///
"""Measure the Q5 correction cache on a saved print. Never emit a modified image."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
from statistics import median

from unicorn import UC_HOOK_CODE
from community_test import IMAGE, positions, reference
from leveling import OUT, ROD_SQUARED, TOWERS, listing
from mesh_build import base, sha
from mesh_test import Machine, check
from path_check import CORNER, MOVE, Print, select

# The stock probe queue, direct tower routine and print queue compare
# the cache age with 15. The what-if tests change only emulator memory.
AGE_TESTS = (0x1bc96,0x1e594,0x1fa08)
CACHE = 0x20000ce8


class SampledPrint(Print):
	def observe(self,cpu,pc,size,offset):
		super().observe(cpu,pc,size,offset)
		if offset==0x1f960:
			self.records.append((self.segments[-1],self.read(CACHE,"3i")))


def run(commands,saved,values,interval):
	c = SampledPrint(b"grid=9\nrim=89")
	c.load(saved,values,IMAGE)
	for pc in AGE_TESTS:
		check(c.cpu.mem_read(base+pc,2)==b"\x0f\x28","Unexpected cache comparison")
		if interval!=15:
			c.cpu.mem_write(base+pc,bytes([interval]))
	c.cpu.ctl_flush_tb()
	age,height,applied = c.read(CACHE,"3i")
	start,end = c.read(0x20001f38,"2i")
	check((start,end)==(80,800))
	steps = Counter()
	peak_jump = refreshes = longest = 0
	coordinates = []
	corner = last_point = None
	for line,cmd in commands:
		c.records = []
		out = c.dispatch(cmd)
		check(not any(s.startswith(("fatal:","Error:","Warning:")) for s in out))
		for ((x,y,z),towers,_,_),cache in c.records:
			coordinates.append((x,y,z))
			age += 1
			fresh = reference(values,x,y,10,False)
			if z>end:
				fresh = 0
			elif z>start:
				fresh = math.trunc(fresh*(end-z)/(end-start))
			if age>=interval or height!=z:
				refreshes += 1
				age,height,applied = 0,z,fresh
				last_point = (x,y)
			check((age,height,applied)==cache,"cache",line,cache,age,height,applied)
			for i,actual in enumerate(towers):
				dx,dy = x-TOWERS[i*2],y-TOWERS[i*2+1]
				check(actual==math.isqrt(ROD_SQUARED-dx*dx-dy*dy)+applied+z,"tower",line,i)
			if z==16:
				steps[applied-fresh] += 1
				longest = max(longest,math.dist(last_point,(x,y))/80)
			if len(coordinates)>1 and z==coordinates[-2][2]==16:
				peak_jump = max(peak_jump,abs(applied-previous))
			previous = applied
		if (match:=MOVE.fullmatch(cmd)) and tuple(map(float,match.groups()[:2]))==CORNER:
			check(coordinates[-1]==(-7167,-33,16))
			corner = dict(line=line,age=age,applied=applied,fresh=fresh)
	check(corner and steps and not c.m.writes and not c.reads)
	if interval==1:
		check(set(steps)=={0} and refreshes==len(coordinates))
	return coordinates,dict(interval=interval,segments=len(coordinates),refreshes=refreshes,
		dense_lookups=len(c.lookups),layer_segments=sum(steps.values()),corner=corner,
		difference_steps=dict(sorted(steps.items())),different=sum(steps.values())-steps[0],
		max_abs_difference_mm=max(map(abs,steps))/80,maximum_age_distance_mm=longest,
		largest_layer_jump_steps=peak_jump)


def lookup_cost(saved):
	m = Machine(IMAGE,saved)
	count = 0
	def tick(cpu,pc,size,user):
		nonlocal count
		count += 1
	m.m.hook_add(UC_HOOK_CODE,tick)
	m.m.ctl_flush_tb()
	lengths = []
	for x,y in positions(10,False):
		count = 0
		m.z(round(x*80),round(y*80),16)
		lengths.append(count)
	return dict(minimum=min(lengths),median=median(lengths),maximum=max(lengths))


def verify(gcode,log):
	original = Path(IMAGE[3]+".candidate").read_bytes()
	commands,_,_ = select(gcode)
	saved = listing(log.read_text(encoding="utf-8-sig").splitlines())
	nodes = positions(10,False)
	check(len(saved)==100 and set(saved)==set(nodes))
	values = [saved[nodes[j*10+i]] for j in range(9,-1,-1) for i in range(10)]
	baseline,first = run(commands,saved,values,15)
	results = [first]
	for interval in (5,1):
		coordinates,row = run(commands,saved,values,interval)
		check(coordinates==baseline)
		results.append(row)
	from grid10 import write_map
	cost = lookup_cost(write_map(values).nv)
	check(original==Path(IMAGE[3]+".candidate").read_bytes())
	report = dict(image=sha(original),gcode=sha(gcode.read_bytes()),log=sha(log.read_bytes()),
		lookup_instructions=cost,simulations=results)
	(OUT/"cadence.json").write_text(json.dumps(report,indent="\t")+"\n",encoding="utf-8")
	for row in results:
		print("PASS interval",row["interval"],"dense lookups",row["dense_lookups"],
			"different layer steps",row["different"],"corner",row["corner"])


if __name__=="__main__":
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("gcode",type=Path)
	parser.add_argument("log",type=Path)
	args = parser.parse_args()
	verify(args.gcode,args.log)
