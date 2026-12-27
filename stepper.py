# /// script
# requires-python = ">=3.11"
# dependencies = ["pyelftools==0.32", "unicorn==2.1.4"]
# ///
"""Drive the stock F103 TIM2 handler from real G33 queue entries. No device I/O."""
import argparse
import json
from pathlib import Path
from itertools import product
import struct
from unicorn import UC_HOOK_CODE
from unicorn import arm_const as reg

from leveling import Controller, IMAGE, OUT, SP, automatic_commands, survey
from mesh_build import base
import mesh_test as q
from mesh_test import D, check, pack

RAM = 0x20000000
STATIC = 0xce8c
QUEUE = RAM+0xcd8
COUNT = RAM+0xce0
TRIGGER = RAM+0x2100
LEFT = RAM+0x2080
TOWER_Z = RAM+0x201c
TIM2 = 0x40000000
INPUT_A = 0x40010808
RELEASED = pack("I",1<<11)
ACTIVE = bytes(4)
PINS = (51,35,30)
HIGH = (0x20ea0,0x20fb0,0x21066)
LOW = (0x21474,0x2148a,0x214a2,0x210ec,0x21104,0x2111c)
STEP = (0x4223018c,0x42230180,0x42218194)


def pins(cpu):
	# MAX switches enabled, MIN switches disabled. The probe has its own input.
	cpu.mem_map(0x40010000,0x2000)
	cpu.mem_map(0x42210000,0x30000)
	cpu.mem_write(0x2000a5a4,bytes([1]*3+[0]*6+[1]*3))
	cpu.mem_write(INPUT_A,RELEASED)


class Timer:
	"""Run interrupts in a second CPU so that the command can pause inside its wait loop."""
	def __init__(self):
		m = q.Machine(IMAGE,simulate_probe=False)
		self.cpu = cpu = m.m
		pins(cpu)
		cpu.mem_map(TIM2,0x1000)
		cpu.mem_write(TIM2+0xc,pack("I",1))
		# IRQ 28, enabled update event. Verify the vector and the probe pin lookup.
		self.vector, = struct.unpack_from("<I",m.binary,(16+28)*4)
		check(self.vector==base+0x2a393)
		table, = struct.unpack_from("<I",m.binary,0xf46c)
		check(struct.unpack_from("<II",m.binary,table-base+32*24)==(INPUT_A-8,1<<11))
		self.direction = [0]*3
		self.ticks = self.batches = 0
		self.total = [0]*3
		self.stack = 0
		self.searches = []
		self.release = True
		for off in (*HIGH,*LOW,0xf3c2,0x38ec8,0x14c3c):
			cpu.hook_add(UC_HOOK_CODE,self.observe,off,base+off,base+off)

	def observe(self,cpu,pc,size,off):
		if off==0xf3c2:
			pin = cpu.reg_read(reg.UC_ARM_REG_R0)
			if pin in PINS:
				self.direction[PINS.index(pin)] = 1 if cpu.reg_read(reg.UC_ARM_REG_R1) else -1
		elif off in HIGH:
			i = HIGH.index(off)
			check(self.direction[i] and not self.active[i])
			self.active[i] = True
			self.moved[i] += self.direction[i]
			self.total[i] += 1
			if i==2 and self.down:
				count = -self.moved[2]
				if count==self.trigger:
					cpu.mem_write(INPUT_A,ACTIVE)
				elif self.bounce and count in (25,26):
					# One short active sample in the middle of the approach.
					cpu.mem_write(INPUT_A,ACTIVE if count==25 else RELEASED)
		elif off in LOW:
			self.active[LOW.index(off)%3] = False
		elif off==0x38ec8:
			self.stops += 1
		elif off==0x14c3c:
			self.samples += 1

	def consume(self,c,*,down=False,trigger=None,bounce=False):
		# Share the complete static RAM state at the queue boundary. Use a
		# separate stack. The wait and exception entry timing are not simulated.
		cpu = self.cpu
		cpu.mem_write(RAM,bytes(c.cpu.mem_read(RAM,STATIC)))
		cpu.mem_write(RAM+0xbab4,pack("I",TIM2))
		cpu.mem_write(INPUT_A,bytes(c.cpu.mem_read(INPUT_A,4)))
		cpu.mem_write(SP-1024,b"\xa7"*1024)
		cpu.reg_write(reg.UC_ARM_REG_SP,SP)
		self.active = [False]*3
		self.moved = [0]*3
		self.stops = self.samples = 0
		self.down,self.trigger,self.bounce = down,trigger,bounce
		current,write,count,read = c.read(QUEUE,"4I")
		check(not current and 0<count<=8 and (read+count)%8==write)
		before = c.read(TOWER_Z,"i")[0]
		for ticks in range(1,50001):
			cpu.mem_write(TIM2+0x10,b"\1\0")
			cpu.reg_write(reg.UC_ARM_REG_LR,q.END|1)
			cpu.emu_start(self.vector,q.END,count=10000)
			check(cpu.reg_read(reg.UC_ARM_REG_PC)==q.END)
			if not cpu.mem_read(COUNT,1)[0]:
				break
		else:
			raise AssertionError("TIM2 did not drain the queue")
		check(cpu.reg_read(reg.UC_ARM_REG_SP)==SP)
		self.stack = max(self.stack,len(bytes(cpu.mem_read(SP-1024,1024)).lstrip(b"\xa7")))
		check(self.stack<1024 and not any(self.active))
		check(all(cpu.mem_read(addr,4)==bytes(4) for addr in STEP))
		c.cpu.mem_write(RAM,bytes(cpu.mem_read(RAM,STATIC)))
		check(c.read(QUEUE,"4I")== (0,write,0,write))
		check(c.read(TOWER_Z,"i")[0]==before+self.moved[2])
		self.ticks += ticks
		self.batches += 1
		if down:
			self.searches.append(dict(switch_after=trigger,ticks=ticks,steps=-self.moved[2],
				remaining=c.read(LEFT,"i")[0],samples=self.samples,stops=self.stops))
			if not self.release:
				c.cpu.mem_write(INPUT_A,ACTIVE)
		return tuple(self.moved)


class Driven(Controller):
	def __init__(self,data,single=False):
		super().__init__(data,single)
		pins(self.cpu)
		self.timer = Timer()
		self.pending = None
		self.bounce = False

	def dispatch(self,command):
		self.seen = 0
		result = super().dispatch(command)
		check(self.seen==len(self.segments))
		return result

	def observe(self,cpu,pc,size,offset):
		if offset==0x14c3c:
			# Execute the unmodified stock switch reader on the main CPU too.
			return
		if offset==0x1f644:
			self.visits.add(offset)
			moves = self.segments[self.seen:]
			self.seen = len(self.segments)
			expected = tuple(sum(s[3][i]*(1 if s[2]&(1<<i) else -1) for s in moves) for i in range(3))
			actual = self.timer.consume(self)
			check(actual==expected,actual,expected)
			return
		super().observe(cpu,pc,size,offset)

	def complete_motion(self):
		if not self.read(COUNT,"I")[0]:
			check(self.fault=="missing" or not self.read(0x20002024,"B")[0]&64)
			self.previous = self.read(D+0xc8,"3i")
			return
		before, = self.read(TOWER_Z,"i")
		goal, = self.read(D+0xd0,"i")
		if self.read(0x20002024,"B")[0]&64:
			x,y = (v/80 for v in self.read(D+0x8c,"2i"))
			self.contacts.append((x,y))
			check(self.read(LEFT,"i")==(-1,) and self.pending is None)
			# Tower rounding can change the search length by one pulse.
			# Set the input one pulse before the desired stop. The
			# next pulse falls between the two switch samples.
			error = int(self.m.surface(x,y))
			steps = before-goal
			z, = self.read(D+0x94,"i")
			check(z==1276 and 0<steps<=600,steps,z)
			expected = 1440+error-z
			trigger = None if self.fault=="missing" else steps-expected-1
			moved = self.timer.consume(self,down=True,trigger=trigger,bounce=self.bounce)
			check(moved[0]==moved[1]==moved[2]<0)
			if trigger is None:
				check(moved[2]==-steps and not self.timer.stops and self.read(LEFT,"i")==(-1,))
				return
			check(moved[2]==-(trigger+1) and self.timer.stops==1)
			check(self.read(TRIGGER,"I")[0]&128 and self.read(LEFT,"i")== (expected,))
			check(self.read(TOWER_Z,"i")[0]==goal+expected)
			self.pending = before
		else:
			moved = self.timer.consume(self)
			check(moved==(goal-before,)*3 and self.pending==goal)
			check(not self.timer.stops)
			self.pending = None
			self.previous = self.read(D+0xc8,"3i")


def failures():
	rows = {}
	for kind in ("early","missing","stuck"):
		c = Driven(b"grid=5\n")
		c.fault = kind
		if kind=="early":
			c.cpu.mem_write(INPUT_A,ACTIVE)
		if kind=="stuck":
			c.timer.release = False
		nv = bytes(c.m.nv)
		output = c.dispatch("G33")
		check(not c.m.writes and c.m.nv==nv and 0x11c98 in c.events,kind,output[:5])
		check(any(s.startswith("fatal:G33 failed!") for s in output))
		check(len(c.timer.searches)==int(kind!="early"))
		rows[kind] = dict(ticks=c.timer.ticks,searches=c.timer.searches)
	return rows


def verify(directory):
	q.S = SP
	automatic_commands(directory)
	rows = []
	for n,edge,single in product(range(5,11),(False,True),(False,True)):
		c = Driven(f"grid={n}\n".encode()+(b"rim=89\n" if edge else b""),single)
		c.bounce = edge!=single
		_,row = survey(c,n,edge)
		timer = c.timer
		check(len(timer.searches)==n*n and c.pending is None)
		check(all(s["stops"]==1 for s in timer.searches))
		check(not c.read(TRIGGER,"I")[0]&128)
		row.update(ticks=timer.ticks,batches=timer.batches,pulses=timer.total,
			stack_written_irq=timer.stack,short_active_pulse=c.bounce,searches=timer.searches)
		rows.append(row)
		print("PASS",row["math"],"grid",n,"rim",row["rim"],timer.ticks,"interrupts",timer.total,"tower pulses",flush=True)
	faults = failures()
	report = dict(image=c.m.report["output"],surveys=rows,faults=faults)
	OUT.mkdir(parents=True,exist_ok=True)
	(OUT/"stepper.json").write_text(json.dumps(report,indent="\t")+"\n",encoding="utf-8")
	print("PASS",sum(r["ticks"] for r in rows),"TIM2 entries and",sum(r["nodes"] for r in rows),
		"probe stops, brief pulse, early, missing and stuck inputs")


if __name__=="__main__":
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("directory",type=Path)
	verify(parser.parse_args().directory)
