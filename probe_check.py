# /// script
# requires-python = ">=3.11"
# dependencies = ["pyelftools==0.32", "unicorn==2.1.4"]
# ///
"""Compare the F103 probe search, failure and return strokes at fixed switch transitions."""
import argparse
from itertools import product
import json
from pathlib import Path
from unicorn import UC_HOOK_CODE
from unicorn import arm_const as reg
from leveling import Controller, OUT, SP, listing
from mesh_build import base, sha, source, stock
import mesh_test as q
from mesh_test import D, E, check, pack
from stepper import COUNT, Driven, LEFT, TOWER_Z

SITES = {0x31c28,0x31f50,0x3226c,0x32782,0x32ae0,0x32d94,0x33048,0x33300,0x341ea}


class Transition(Driven):
	"""Use identical switch events for stock and patched firmware, independent of the target Z."""
	def __init__(self,single,raw,trigger):
		super().__init__(b"grid=5\n",single)
		self.trigger = trigger
		self.sites = set()
		if raw:
			self.use_stock(raw)
			self.timer.cpu.mem_write(base,raw.ljust(len(self.m.binary),b"\xff"))
			self.timer.cpu.ctl_flush_tb()
		else:
			at = self.m.report["symbols"]["bounded_drop"]
			def reached(cpu,pc,size,user):
				self.sites.add(cpu.reg_read(reg.UC_ARM_REG_LR)-base-5)
			self.cpu.hook_add(UC_HOOK_CODE,reached,None,at,at)

	def observe(self,cpu,pc,size,offset):
		if offset==0x1f644:
			# The full XY pulse check is in stepper.py. Here the timer runs
			# every vertical search and return, including the stock failure.
			self.seen = len(self.segments)
			return Controller.observe(self,cpu,pc,size,offset)
		super().observe(cpu,pc,size,offset)

	def complete_motion(self):
		if not self.read(COUNT,"I")[0]:
			self.previous = self.read(D+0xc8,"3i")
			return
		if not self.read(0x20002024,"B")[0]&64:
			return super().complete_motion()
		self.contacts.append(tuple(v/80 for v in self.read(D+0x8c,"2i")))
		origin, = self.read(TOWER_Z,"i")
		goal, = self.read(D+0xd0,"i")
		target, = self.read(D+0x94,"i")
		check(self.read(LEFT,"i")==(-1,) and self.pending is None)
		moved = self.timer.consume(self,down=True,trigger=self.trigger)
		check(moved[0]==moved[1]==moved[2]<0)
		left, = self.read(LEFT,"i")
		if self.trigger is None:
			check(moved[2]==goal-origin and left==-1 and not self.timer.stops)
		else:
			check(moved[2]==-self.trigger-1 and self.timer.stops==1)
			check(origin+moved[2]==goal+left)
			self.pending = origin
		self.timer.searches[-1].update(target=target,length=origin-goal,
			stopped_z=None if left<0 else target+left)


def measure(raw,single,cmd,method,trigger):
	c = Transition(single,raw,trigger)
	if cmd=="G30":
		c.dispatch("G1 Z23 F1200")
	if method:
		# Keep all corners of the alternative plane patterns inside the bed.
		c.cpu.mem_write(0x2000a505,bytes([method]))
		c.cpu.mem_write(E+0x330,pack("6f",-40,-40,40,-40,-40,40))
	output = c.dispatch(cmd)
	searches = c.timer.searches
	check(searches and c.pending is None,cmd,method)
	check(not any("NAN" in line for line in output))
	if trigger is None:
		check(len(searches)==1 and any(s.startswith("fatal:") for s in output),cmd,output[:4])
		check(not c.m.writes and not c.read(COUNT,"I")[0])
		if not raw:
			check(not c.read(0x20002024,"B")[0]&64)
	else:
		count = {"G30":1,"G32 S2":(3,25,4)[method],"G33":21 if raw else 25}[cmd]
		check(len(searches)==count and sum(s.startswith("Z-probe:") for s in output)==count)
		check(not any(s.startswith(("fatal:","Error:")) for s in output),cmd,output[:4])
		if not raw and cmd=="G33":
			expected = max(-159,min(159,399-trigger))
			check(set(listing(output).values())=={expected},trigger,set(listing(output).values()))
	for row in searches:
		check(row["target"]==(-31760 if raw else 1276),cmd,row)
		check(row["length"]==(33600-int(not single) if raw else 564),cmd,row)
		if trigger is not None:
			check(row["stopped_z"]==1839-trigger-int(bool(raw) and not single),cmd,row)
	return dict(command=cmd,method=method,stock=bool(raw),single=single,trigger=trigger,
		contacts=len(searches),first=searches[0],sites=sorted(c.sites))


def limits():
	# Probe height is configurable. Reject negative, zero, nonfinite or
	# unsupported values. Do not send a positive, zero or overlong stroke.
	c = Controller(b"grid=5\n")
	count = 0
	for height,stop in [(18,1276),(18.5,1316),(20,1436)]:
		c.cpu.mem_write(E+0x328,pack("f",height))
		for distance in (-2500,-1,0,1,160,564,599,600,601,12000):
			c.cpu.mem_write(D+0x94,pack("i",stop+distance))
			expected = distance if 0<distance<=600 else 0
			check(c.m.call("drop_distance")==expected,height,distance)
			count += 1
	for addr,fmt,bad in (
		(E+0x328,"f",[-1,0,1.5,211,float("nan"),float("inf")]),
		(0x2000a504,"B",[0,2]),(0x2000a622,"B",[0,2,255]),(0x2000a44c,"B",[2]),
		(E+0x320,"f",[1]),(E+0x324,"f",[-1]),(D+0x2c,"f",[79.5]),
		(D+0x94,"i",[-1,0,1276,1877,16800,2147483647,-2147483648]),
	):
		c = Controller(b"grid=5\n")
		c.cpu.mem_write(D+0x94,pack("i",1840))
		check(c.m.call("drop_distance")==564)
		for value in bad:
			c.cpu.mem_write(addr,pack(fmt,value))
			c.cpu.mem_write(LEFT,pack("i",100))
			c.cpu.mem_write(0x20002024,b"\x60")
			c.m.call("bounded_drop")
			check(c.read(LEFT,"i")==(-1,) and c.read(0x20002024,"B")== (32,))
			check(not c.read(COUNT,"I")[0] and not c.m.writes and not c.contacts)
			count += 1
	return count


def verify(directory):
	q.S = SP
	raw = stock(directory,source[0])
	tested = limits()
	results = []
	for cmd,method in [("G30",0),("G32 S2",0),("G32 S2",1),("G32 S2",2),("G33",0)]:
		for single,trigger,original in product((False,True),(399,None),(raw,None)):
			results.append(measure(original,single,cmd,method,trigger))
	# Test fixed, earlier and later inputs near both ends of the accepted range.
	for single,trigger in product((False,True),(239,240,558,559)):
		results.append(measure(None,single,"G33",0,trigger))
	check({site for row in results for site in row["sites"]}==SITES)
	report = dict(stock=sha(raw),image=sha(Path("build/F103-community.candidate").read_bytes()),
		limits=tested,comparisons=results)
	OUT.mkdir(parents=True,exist_ok=True)
	(OUT/"probe.json").write_text(json.dumps(report,indent="\t")+"\n",encoding="utf-8")
	print("PASS",tested,"limit cases and",len(results),"command cases at all nine downward probe sites")
	print("PASS stock vs limited search, fixed switch timing and no signal, G30, three G32 patterns and G33")


if __name__=="__main__":
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("directory",type=Path)
	verify(parser.parse_args().directory)
