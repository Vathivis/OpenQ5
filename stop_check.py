# /// script
# requires-python = ">=3.11"
# dependencies = ["pyelftools==0.32", "unicorn==2.1.4"]
# ///
"""Exercise the actual F103 fatal path, temperature service and TIM4 outputs offline."""
import argparse
from itertools import product
import json
from pathlib import Path
from unicorn import UC_HOOK_CODE
from unicorn import arm_const as reg
from leveling import EXT, OUT, SP, automatic_commands
from mesh_build import base, sha, source, stock
import mesh_test as q
from mesh_test import D, check, pack
from probe_check import Transition
from stepper import ACTIVE, COUNT, INPUT_A

TIM4 = 0x40000800
BED = 0x200016cc
DUTY = 0x2000ce08
DUE = 0x2000ce86
COMMANDS = 0x20002440
REASON = COMMANDS+0x78
OUTPUTS = (0x40011010,0x40010810)  # GPIOC bit 3, GPIOA bit 0
FULL = (255,255)
OFF = (0,0)


class FaultTest(Transition):
	"""Use the stock motor disable, heater setters and optional recovery move."""
	def __init__(self,single,raw,trigger=None):
		super().__init__(single,raw,trigger)
		self.stops = []
		self.disables = []
		self.heater_calls = []
		self.recovery = []
		self.fatal = None
		for off in (0x2fbf4,0x2ff18,0xf3c2):
			self.cpu.hook_add(UC_HOOK_CODE,self.observe,off,base+off,base+off)
		# Use the stock derived config, analog input selection and channel setup.
		# Drive limit 255 is a test of maximum duty, independent of stored PID data.
		for off,fmt,values in (
			(5,"3B",(1,1,1)),(0x75,"B",(1,)),(0x64,"2f",(275,110)),(0x18,"f",(367,)),
			(0x2c,"f",(200,)),(0x40,"f",(1000,)),(0xfe,"2B",(230,40)),
			(0x100,"3f",(24,.88,80)),(0x10c,"2B",(255,1))):
			self.cpu.mem_write(0x2000a448+off,pack(fmt,*values))
		for off in (0x3f9e8,0x2ebf8,0x3103c):
			self.m.call(off+0x7c)
		check(self.read(0x2000a5b8,"B")== (2,) and self.read(0x2000a5d8,"B")== (2,))
		check(self.read(EXT+0x14,"2B")== (29,0) and self.read(EXT+0x30,"4B")== (0,1,0,1))
		check(self.read(BED,"4B")== (1,1,1,0) and self.read(0x20001724,"2I")== (EXT+0x30,BED))
		self.cpu.mem_write(0x20001745,b"\xff")  # Idle autotune channel from static RAM.
		self.cpu.mem_map(0x40000000,0x1000)
		self.cpu.mem_write(TIM4+12,pack("I",1))
		self.vector, = self.read(base+(16+30)*4,"I")
		check(self.vector==base+0x2a3d7)
		table, = self.read(base+0xf46c,"I")
		for index,port in enumerate(OUTPUTS):
			check(self.read(table+(57+index)*24,"2I")== (port-16,(8,1)[index]))
		# Synthetic DMA samples. The original filter and type 1 tables produce
		# distinct temperatures below both setpoints. Init on a cold machine.
		self.cpu.mem_write(0x2000ce30,pack("3H",3900,0,3800))
		self.dispatch("M104 S210")
		self.dispatch("M140 S60")
		self.timer4(390)
		self.regulate()
		check(self.dispatch("M105")==["T:26.40 /210 B:36.33 /60 B@:255 @:255"])
		check(self.timer4(390)==[(1,0),(1,0)])
		self.dispatch("G1 X12 Y15 Z23 F1200")
		self.heater_calls.clear()

	def observe(self,cpu,pc,size,point):
		arg = cpu.reg_read(reg.UC_ARM_REG_R0)
		if point==0x159a8:
			self.stops.append(arg)
			return
		if point==0x1c8a8:
			self.recovery.append(self.read(0x20001ffc,"3f"))
			# The vertical search already updated the planned towers.
			self.previous = self.read(D+0xc8,"3i")
			return
		if point==0xf3c2:
			if self.stops:
				self.disables.append((arg,cpu.reg_read(reg.UC_ARM_REG_R1)))
			return
		if point in (0x2fbf4,0x2ff18):
			self.heater_calls.append((point,arg))
			return
		if point==0x29b28:
			self.fatal = self.read(D+0x8c,"3i")
		super().observe(cpu,pc,size,point)

	def timer4(self,count):
		# Read both port registers after each interrupt. Clear the model's
		# write-only registers so a later write can be distinguished.
		writes = [set(),set()]
		cpu = self.cpu
		cpu.reg_write(reg.UC_ARM_REG_SP,SP)
		for _ in range(count):
			cpu.mem_write(TIM4+16,pack("H",1))
			cpu.reg_write(reg.UC_ARM_REG_LR,q.END|1)
			cpu.emu_start(self.vector,q.END,count=1000)
			check(cpu.reg_read(reg.UC_ARM_REG_PC)==q.END and cpu.reg_read(reg.UC_ARM_REG_SP)==SP)
			for i,port in enumerate(OUTPUTS):
				set_bits,clear_bits = self.read(port,"II")
				mask = (8,1)[i]
				if set_bits or clear_bits:
					writes[i].add((int(bool(set_bits&mask)),int(bool(clear_bits&mask))))
					cpu.mem_write(port,bytes(8))
		check(self.read(0x2000cd84,"2H")== (3900,3800))
		return [next(iter(events)) if len(events)==1 else None for events in writes]

	def regulate(self):
		# Run the periodic service from the due test to the return from
		# the control loop. Exclude the unrelated UI and fan services.
		check(self.read(DUE,"B")== (1,))
		self.cpu.reg_write(reg.UC_ARM_REG_SP,SP)
		self.cpu.emu_start(base+0x1081b,base+0x1082a,count=50000)
		check(self.cpu.reg_read(reg.UC_ARM_REG_PC)==base+0x1082a)
		check(self.cpu.reg_read(reg.UC_ARM_REG_SP)==SP and self.read(DUE,"B")== (0,))

	def targets(self):
		return self.read(EXT+0x3c,"f")+self.read(BED+12,"f")

	def queue_gate(self,latched):
		# Enter both stock input paths after parsing. Stop immediately
		# before either enqueue or rejection, without touching a UART.
		slot = COMMANDS+0x7c
		for off in (0x2838c,0x28d7a):
			for flags,code in ((4,1),(4,28),(2,104),(2,140),(2,999)):
				self.cpu.mem_write(slot,pack("4H",flags,0,code if flags==4 else 0,code if flags==2 else 0))
				self.cpu.reg_write(reg.UC_ARM_REG_R4,COMMANDS)
				self.cpu.reg_write(reg.UC_ARM_REG_R0,flags)
				self.cpu.reg_write(reg.UC_ARM_REG_R6,slot)
				expect = 0x2839e if latched and code!=999 else 0x283b6
				self.cpu.emu_start(base+off+1,base+expect,count=14)
				check(self.cpu.reg_read(reg.UC_ARM_REG_PC)==base+expect,off,code,latched)


def run_case(raw,single,command,fault):
	c = FaultTest(single,raw,399 if fault in ("stuck","none") else None)
	check(c.targets()==(210,60) and c.read(DUTY,"2B")==FULL and not c.m.writes)
	if fault=="early":
		c.cpu.mem_write(INPUT_A,ACTIVE)
	if fault=="stuck":
		c.timer.release = False
	if fault=="invalid":
		c.cpu.mem_write(0x2000a504,b"\0")
	before = bytes(c.m.nv)
	lines = c.dispatch(command)
	fatal = fault not in ("none","invalid")
	check(any(line.startswith("fatal:") for line in lines)==fatal,command,lines[-3:])
	held = fatal and (not raw or command in ("G29","M999 S1"))
	reason, = c.read(REASON,"I")
	check(bool(reason)==held,command,reason)
	check(not c.read(COUNT,"I")[0])
	if fatal:
		check(c.fatal is not None and c.stops==[int(bool(raw))])
		check(c.disables==[(49,1),(13,1),(34,1),(29,1)],c.disables)
		check(bool(c.recovery)==bool(raw))
		check(c.heater_calls==([] if raw else [(0x2fbf4,0),(0x2ff18,0)]))
		if raw and command=="G33":
			check(c.recovery==[(12,15,23)] and c.other_moves[-1]==(12,15,33))
		if not raw:
			check(c.read(D+0x8c,"3i")==c.fatal and 0x29ba8 not in c.events)
			check(c.read(0x20002025,"B")[0]&8)
	else:
		check(not (c.recovery or c.stops or c.heater_calls or c.disables))
		if fault=="invalid":
			check(not c.contacts and not c.segments)
	if fault!="none":
		check(not c.m.writes and c.m.nv==before)
	# The target setters take effect first. The previous output can
	# persist until the control service and the next PWM cycle.
	stopped = fatal and not raw
	check(c.targets()==(OFF if stopped else (210,60)))
	check(c.read(DUTY,"2B")==FULL)
	c.regulate()
	duty = c.read(DUTY,"2B")
	check(duty==(OFF if stopped else FULL))
	pins = c.timer4(512)
	check(pins==([(0,1)]*2 if stopped else [(1,0)]*2),pins)
	c.queue_gate(held)
	if held:
		check(c.dispatch("M999")==["info:Continue from fatal state"])
		check(c.read(REASON,"I")== (0,))
		c.queue_gate(False)
		if stopped:
			check(c.targets()==OFF and c.read(DUTY,"2B")==OFF)
	return dict(command=command,fault=fault,single=single,stock=bool(raw),latched=held,
		at_error=c.fatal,after=c.read(D+0x8c,"3i"),recovery_base=c.recovery,
		targets=c.targets(),duty=duty,pin_writes=pins,stops=c.stops)


def verify(directory):
	q.S = SP
	automatic_commands(directory)
	raw = stock(directory,source[0])
	rows = []
	for original,single,cmd in product((None,raw),(False,True),("G29","G30","G32 S2","G33","M999 S1")):
		rows.append(run_case(original,single,cmd,"test" if cmd=="M999 S1" else "missing"))
	for single,fault in product((False,True),("early","stuck","invalid","none")):
		rows.append(run_case(None,single,"G33",fault))
	report = dict(image=sha(Path("build/F103-community.candidate").read_bytes()),stock=sha(raw),cases=rows)
	OUT.mkdir(exist_ok=True,parents=True)
	(OUT/"stop.json").write_text(json.dumps(report,indent="\t")+"\n",encoding="utf-8")
	print("PASS",len(rows),"fault and control runs, TIM4, heater requests, GPIO writes and queue gates")


if __name__=="__main__":
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("directory",type=Path)
	verify(parser.parse_args().directory)
