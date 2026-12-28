# /// script
# requires-python = ">=3.11"
# dependencies = ["pyelftools==0.32", "unicorn==2.1.4"]
# ///
"""F103 command, calibration, probe, planner and serial output integration tests."""
import argparse
import json
import math
from pathlib import Path
import re
from zipfile import ZipFile

from unicorn import UC_HOOK_CODE
from unicorn import arm_const as reg
from community_test import IMAGE, positions
from gcode_replay import AFTER_COMMAND, INPUT, PARSER, Interpreter
from mesh_build import base, sha, source, stock
import mesh_test as q
from mesh_test import D, E, LAST, ORIGIN, bits, check, pack
import sd_fixture as sd
from verify import tower

CONFIG_SHA = "6873948d13991057f17570aac10ba4e0af51c363b46526ea4395c2b4cb3b46b0"
SP = 0x2000f690
STACK_BASE = INPUT+0x100
FIFO = 0x2000b700  # Synthetic receive buffer for the G333 command generator.
ROD_SQUARED = (215*80)**2
TOWERS = [round(106.7*80*fn(math.radians(a))) for a in (210,330,90) for fn in (math.cos,math.sin)]
EXT = 0x20001324
OUT = Path("build/community")


def automatic_commands(directory):
	# These are the defaults in this archive. A printer can have different saved settings.
	stock(directory,source[0])
	with ZipFile(directory/source[0][0]) as z:
		name, = [s for s in z.namelist() if s.endswith("/robin_nano_config.txt")]
		config = z.read(name)
	check(sha(config)==CONFIG_SHA,"Unexpected Q5 configuration")
	settings = {}
	for line in config.splitlines():
		if line.startswith(b">"):
			key,value = re.split(r"[:\s]+",line[1:].partition(b"#")[0].decode("ascii").strip(),maxsplit=1)
			settings[key] = value
	for key,expected in {
		"Z_MAX_LENGTH":210, "Z_PROBE_HEIGHT":18, "Z_PROBE_SPEED":2, "Z_PROBE_XY_SPEED":30,
		"Z_PROBE_X1":-80, "Z_PROBE_X2":80, "Z_PROBE_X3":0, "Z_PROBE_Y1":-48,
		"Z_PROBE_Y2":-48, "Z_PROBE_Y3":85, "BED_LEVELING_METHOD":0, "BED_LEVELING_GRID_SIZE":5,
		"FEATURE_Z_PROBE":1, "Z_PROBE_ON_HIGH":0, "STEPPER_HIGH_DELAY":0, "cfg_G33_delta_radius":86,
		"DELTA_DIAGONAL_ROD":215, "ROD_RADIUS":106.7, "DELTA_MAX_RADIUS":105,
		"DELTA_FLOOR_SAFETY_MARGIN_MM":15, "EXT0_STEPS_PER_MM":367,
		"XAXIS_STEPS_PER_MM":80, "YAXIS_STEPS_PER_MM":80, "ZAXIS_STEPS_PER_MM":80,
		"cfg_leveling_mode":1, "NUM_EXTRUDER":1, "MAX_FEEDRATE_EXT0":200, "MAX_ACCELERATION_EXT0":1000,
		"MIN_EXTRUDER_TEMP":175, "EXT0_HEAT_MANAGER":1, "EXT0_PID_INTEGRAL_DRIVE_MAX":230,
		"EXT0_PID_INTEGRAL_DRIVE_MIN":40, "EXT0_PID_P":24, "EXT0_PID_I":0.88, "EXT0_PID_D":80,
		"HAVE_HEATED_BED":1, "EXT0_TEMPSENSOR_TYPE":1, "EXT1_TEMPSENSOR_TYPE":1,
		"HEATED_BED_SENSOR_TYPE":1, "MAX_EXTRUDER_TEMP":275, "MAX_HEATED_BED_TEMP":110,
		"X_ENABLE_ON":0, "Y_ENABLE_ON":0, "Z_ENABLE_ON":0, "EXT0_ENABLE_ON":0,
	}.items():
		check(float(settings[key])==expected,key)
	for axis in "XYZ":
		for name,value in (("ENDSTOP_{}_MIN_INVERTING",1),("ENDSTOP_{}_MAX_INVERTING",0),
			("MIN_HARDWARE_ENDSTOP_{}",0),("MAX_HARDWARE_ENDSTOP_{}",1),("INVERT_{}_DIR",0),
			("FEATURE_TWO_{}STEPPER",0)):
			check(int(settings[name.format(axis)])==value,name,axis)
	check([settings[f"cfg_endstop_high_diff{i}"] for i in range(1,4)]==["-80,-48","80,-48","0,90"])
	return settings["cfg_auto_leveling_cmd"].strip(";").split(";")


class Controller(Interpreter):
	"""Use the original motion queue. Simulate homing and the probe switch at the wait for motion."""
	command_start = base + PARSER
	command_stop = base + AFTER_COMMAND

	def __init__(self,data,single=False,*,fail_sector=None,image=IMAGE,original=None,program=None):
		q.MODE = 0x2000a44c
		if program is not None:
			check(original is None)
			super().__init__("reconstructed",None,q.ZERO,single,image=source[0],program=program)
		elif original is None:
			super().__init__("community",None,q.ZERO,single,image=image)
		else:
			super().__init__("reference",original,q.ZERO,single,image=source[0])
		self.events = []
		self.contacts = []
		self.other_moves = []
		self.fault = None
		self.serial = bytearray()
		self.depths = {}
		self.reads = sd.attach(self.m,data,fat32=True,fail=fail_sector)
		for offset in (0x17484,0x10860,0x14c3c,0x1c8a8,0x159a8,0x2cbe6,0xf480,0xf8c4,
				0x34120,0x33f74,0x3404a,0x34d70,0x37db0,0x19f8a,0x19f9e,0x1d3c0,
				0x11c42,0x11c94,0x11c98,0x11ca4,0x11cbe,0x29b28,0x29ba8,0x1a43a):
			pc = base+offset
			self.cpu.hook_add(UC_HOOK_CODE,self.observe,offset,pc,pc)
		self.seed()

	def use_stock(self,raw):
		"""Run original commands after seeding the unchanged startup functions."""
		check(sha(raw)==source[0][1] and len(raw)<=len(self.m.binary))
		self.cpu.mem_write(base,raw.ljust(len(self.m.binary),b"\xff"))
		self.cpu.ctl_flush_tb()

	def seed(self):
		# Feed the recovered settings into the original derived-parameter and
		# EEPROM default routines. Bypass file import and hardware setup.
		cfg = 0x2000a448
		# The stock settings loop services the independent watchdog once per extruder.
		self.cpu.mem_map(0x40003000,0x1000)
		for offset,fmt,values in (
			(4,"B",[3]),(12,"3f",[80]*3),(0x74,"B",[1]),(0xac,"4f",[105,180.8,215,15]),
			(0xbc,"2B",[1,0]),(0xc0,"7f",[18,-80,-48,80,-48,0,85]),
			(0xe4,"2f",[106.7,5]),(0xec,"2f",[2,30]),(0x158,"i",[86]),
		):
			self.cpu.mem_write(cfg+offset,pack(fmt,*values))
		self.cpu.mem_write(0x2000a5a4,bytes(0xa0))
		self.m.call(0x3f9e8+0x7c)
		check(self.read(0x2000a622,"B")== (1,))
		check(self.read(0x2000a608,"f")== (15,))
		check(self.read(0x2000a5e0,"3f")== (210,330,90))
		for addr,fmt,values in (
			# Model one hot end and the bed. The fixture supplies sensor values only.
			(0x20001724,"2I",[EXT+0x30,0x200016cc]),(0x20001748,"I",[EXT]),
			(EXT+0x10,"f",[367]),(EXT+0x18,"3f",[200,1000,10]),
			(EXT+0x33,"B",[1]),(EXT+0x38,"f",[210]),(EXT+0x48,"2B",[230,40]),
			(EXT+0x4c,"3f",[24,0.88,80]),(0x2000a4a8,"f",[175]),
			(0x2000209c,"i",[210*80]),(0x200020bc,"f",[210]),(0x2000205c,"f",[105**2]),
			(0x20001f50,"f",[367]),(0x20001f60,"f",[1/367]),(D+0x148,"f",[106.7]),
			(0x200020cc,"i",[100]),  # Flow percentage reapplied on extruder selection.
			(D+8,"2i",[3440,6880]),
			(0x20002050,"3I",[bits(ROD_SQUARED) if self.single else ROD_SQUARED]*3),
			(0x20002064,"7i",[1200,*TOWERS]),(0x200028a0,"I",[0x2000ce80]),
			(0x2000ba6c,"I",[FIFO]),(0x2000a420,"6i",[-80,-48,80,-48,0,90]),
		):
			self.cpu.mem_write(addr,pack(fmt,*values))
		self.cpu.mem_write(E,bytes(2048))
		self.m.call(0x356a4+0x7c)
		check(self.read(E+0x320,"11f")== (0,0,18,2,-80,-48,80,-48,0,85,30))
		check(self.read(E+0x379,"2h")== (180,70) and self.read(E+0x385,"3f")== (210,330,90))
		check(self.m.nv==self.cpu.mem_read(E,2048))
		check(all(i+n<=0x44c for i,n in self.m.writes))
		self.m.writes.clear()
		ok,self.home = tower(self.m,0,0,210*80)
		check(ok==1)
		self.homed()

	def homed(self):
		self.previous = self.home
		for i in (0x8c,0x9c):
			self.cpu.mem_write(D+i,pack("3i",0,0,210*80))
		self.cpu.mem_write(D+0xc8,pack("3i",*self.previous))
		self.cpu.mem_write(D+0xd8,pack("3f",0,0,210))

	def complete_motion(self):
		# The stock probe routine first queues a full downward search. The
		# real step interrupt would halt it and record a remaining step count
		# and a tower position. Supply just those two results at the wait.
		if self.read(0x20002024,"B")[0]&64:
			x,y = (v/80 for v in self.read(D+0x8c,"2i"))
			self.contacts.append((x,y))
			if self.fault=="missing":
				return
			if self.command=="G30":
				error = int(x)//10+3
			elif self.command=="G33":
				error = 161 if self.fault=="height" else self.m.surface(x,y)
			else:
				error = self.plane_height(x,y)
			remaining = round(18*80+error)-self.read(D+0x94,"i")[0]
			check(remaining>0)
			self.cpu.mem_write(0x20002080,pack("i",remaining))
			self.cpu.mem_write(0x2000201c,pack("i",self.read(D+0xd0,"i")[0]+remaining))
		else:
			self.previous = self.read(D+0xc8,"3i")
			if self.fault=="stuck" and self.m.probes:
				self.cpu.mem_write(0x20002100,pack("I",128))

	def plane_height(self,x,y):
		return 0

	def nv_access(self,write,offset,buf,count):
		check(0<=offset<offset+count<=len(self.m.nv))
		if write:
			self.m.writes.append((offset,count))
			self.m.nv[offset:offset+count] = self.cpu.mem_read(buf,count)
		else:
			self.cpu.mem_write(buf,bytes(self.m.nv[offset:offset+count]))

	def observe(self,cpu,pc,size,offset):
		lr = cpu.reg_read(reg.UC_ARM_REG_LR)
		def finish(result=0):
			cpu.reg_write(reg.UC_ARM_REG_R0,result)
			cpu.reg_write(reg.UC_ARM_REG_PC,lr)
		if offset==0x2cbe6:
			self.serial.append(cpu.reg_read(reg.UC_ARM_REG_R1)&255)
			finish(1)
		elif offset==0x10860:
			if lr==base+0x1c84f:
				self.complete_motion()
			finish()
		elif offset==0x14c3c:
			if self.fault=="early":
				cpu.mem_write(0x20002100,pack("I",128))
			finish()
		elif offset in (0x1c8a8,0x159a8,0x17484):
			# stop_check.py executes the full stop path and records the output writes.
			self.events.append(offset)
			if offset==0x17484:
				self.homed()
			finish(1)
		elif offset in (0xf8c4,0xf480):
			self.nv_access(offset==0xf8c4,*(cpu.reg_read(reg.UC_ARM_REG_R0+i) for i in range(3)))
			finish()
		elif offset==0x34120:
			self.m.probes.append(tuple(v/80 for v in self.read(D+0x8c,"2i")))
		elif offset==0x33f74:
			self.m.start += 1
		elif offset==0x3404a:
			self.m.end += 1
		elif offset==0x1eaa0:
			self.visits.add(offset)
			dest = tuple(v/80 for v in self.read(D+0x9c,"3i"))
			if lr==base+0x19f8b:
				self.m.moves.append(dest)
				if self.fault=="queue":
					finish()
			else:
				self.other_moves.append(dest)
		elif offset==0x19f8a:
			check(cpu.reg_read(reg.UC_ARM_REG_R0)==int(self.fault!="queue"),"Unexpected queue result")
		elif offset==0x19f9e:
			check(self.segments and self.segments[-1][0]==tuple(round(v*80) for v in self.m.moves[-1]))
		elif offset in (0x1f960,0x1f644,0x14a30,0x107b0,0x27924,0x114e2,0x1fa30,0x1fbc2,0x1fea4):
			super().observe(cpu,pc,size,offset)
		else:
			self.events.append(offset)

	def dispatch(self,command):
		self.command = command
		self.events.clear()
		self.serial.clear()
		self.visits.clear()
		self.segments.clear()
		self.contacts.clear()
		cpu = self.cpu
		cpu.mem_write(STACK_BASE,b"\xa7"*(SP-STACK_BASE))
		cpu.mem_write(INPUT,command.encode("ascii")+b"\0")
		cpu.reg_write(reg.UC_ARM_REG_SP,SP)
		cpu.reg_write(reg.UC_ARM_REG_LR,q.END|1)
		cpu.reg_write(reg.UC_ARM_REG_R0,INPUT)
		try:
			cpu.emu_start(self.command_start|1,self.command_stop,count=50000000)
			check(cpu.reg_read(reg.UC_ARM_REG_PC)==self.command_stop and 0x14a30 in self.visits)
		except Exception as exc:
			where = cpu.reg_read(reg.UC_ARM_REG_PC)-base
			raise RuntimeError(f"Failed {command} at {where:#x}") from exc
		# Use a fill pattern. A global memory-write hook changes Thumb IT behaviour.
		depth = len(bytes(cpu.mem_read(STACK_BASE,SP-STACK_BASE)).lstrip(b"\xa7"))
		check(0<depth<SP-STACK_BASE,command,"stack fill exhausted")
		self.depths[command] = max(depth,self.depths.get(command,0))
		return self.serial.decode("ascii").splitlines()

	def generated(self):
		# Let the original G333 service fill its 96-byte queue. Consume one batch.
		self.m.call(0x2ce28+0x7c,0x2000ba5c)
		data = bytes(self.cpu.mem_read(FIFO,96))
		w,r = self.read(FIFO+96,"2I")
		check(w<96 and r<96)
		self.cpu.mem_write(FIFO+100,pack("I",w))
		return (data[r:w] if r<=w else data[r:]+data[:w]).decode("ascii").splitlines()


def listing(lines):
	result = {}
	for line in lines:
		if not line.startswith("G33 X"):
			continue
		match = re.fullmatch(r"G33 X(-?\d+\.\d{4}) Y(-?\d+\.\d{4}) Z(-?\d+\.\d{3})",line)
		check(match,line)
		x,y,z = map(float,match.groups())
		check((x,y) not in result)
		result[x,y] = round(z*80)
	return result


def memory(c):
	nv = c.m.nv
	check(nv==c.cpu.mem_read(E,2048),"Stale EEPROM mirror")
	check(nv[0x68]==(sum(nv[:0x44c])-nv[0x68])&255,"Stock settings checksum")


def survey(c,n,edge):
	expected = positions(n,edge)
	m = c.m
	previous = len(m.writes)
	previous_probes = len(m.probes)
	lines = c.dispatch("G33")
	check(lines[0]==("Q5 rim=89 grid=" if edge else "Q5 grid=")+str(n),lines[:2])
	check(lines[1]=="Z correction disabled" and lines[-1]=="Z correction enabled")
	check(sum(line.startswith("Z-probe:") for line in lines)==n*n)
	check(c.reads==[0,sd.PARTITION,sd.FSINFO,sd.ROOT32,sd.FILE32])
	check(c.contacts==m.probes[previous_probes:]==expected and len(m.moves)==n*n)
	check(m.moves==[(x,y,23.0) for x,y in expected])
	check(c.other_moves[-1]==(0,0,23.1) and c.segments[0][0]==(0,0,1848))
	check({0x11ca4,0x1a43a,0x34d70,0x37db0}<=set(c.events) and 0x29b28 not in c.events)
	check({0x1f960,0x1f644,0x1fbc2 if c.single else 0x1fea4}<=c.visits)
	saved = listing(lines)
	check(saved=={p:m.surface(*p) for p in expected},"Wrong height or node order")
	memory(c)
	writes = m.writes[previous:]
	slot = [(o,s) for o,s in writes if o>=ORIGIN]
	check(len(slot)==50 and all(o+s<=LAST for o,s in slot))
	check(all(o+s<=0x44c for o,s in writes if o<ORIGIN))
	# Compare every published Cartesian endpoint to independent delta geometry.
	# Integer firmware takes the floor. Single precision rounds within one step.
	peak = 0
	for (x,y,z),towers,_,_ in c.segments:
		peak = max(peak,x*x+y*y)
		check(1840<=z<=1848 and peak<=7600**2,"Out of travel range",x,y,z)
		for i,actual in enumerate(towers):
			radicand = ROD_SQUARED-(x-TOWERS[2*i])**2-(y-TOWERS[2*i+1])**2
			expected_z = z+math.isqrt(radicand)
			check(0<=actual-expected_z<=int(c.single),x,y,z,i,actual,expected_z)
	row = dict(grid=n,rim=89 if edge else None,math="float" if c.single else "integer",
		nodes=n*n,segments=len(c.segments),max_radius_mm=math.sqrt(peak)/80,
		stack_bytes_written=c.depths["G33"],
		settings_writes=len(writes)-len(slot),map_writes=len(slot))
	check(listing(c.dispatch("G33 L0"))==saved)
	return saved,row


def cycle(commands):
	c = Controller(b"grid=9\nrim=89\n")
	check(c.dispatch("M115")[0]=="FIRMWARE_NAME:Robin Q5-2.8-CFG-F103")
	# Write a consistent settings record for the synthetic machine before M206 reloads it.
	c.dispatch("M500")
	memory(c)
	executed = []
	for cmd in commands:
		executed.append(cmd)
		if cmd=="G33":
			saved,row = survey(c,9,True)
			continue
		result = c.dispatch(cmd)
		check(not any(s.startswith(("Error:","Warning:","fatal:")) or "NAN" in s for s in result),cmd,result)
		if cmd=="G333":
			batches = []
			for _ in range(5):
				batch = c.generated()
				if not batch:
					break
				batches.append(batch)
				for extra in batch:
					executed.append(extra)
					check(not any(s.startswith(("Error:","Warning:","fatal:")) for s in c.dispatch(extra)))
			check(batches==[
				["G28","G1 Z50","G1 X-80 Y-48","G30"],
				["G1 X80 Y-48","G30"],
				["G1 X0 Y90","G30","G28"],
				["M206 T1 P893 S20","M206 T1 P895 S0","M206 T1 P897 S10"],
			],batches)
			check(c.read(0x2000cda8,"4B")== (0,0,0,0) and c.read(E+893,"3h")== (20,0,10))
		if cmd=="G32 S2":
			check(c.contacts==[(-80,-48),(80,-48),(0,85)])
			check(c.read(D+8,"2i")== (3440,6880))
			check(c.read(0x20002064,"7i")== (1200,*TOWERS))
			check(c.read(0x20002050,"3I")== (ROD_SQUARED,)*3)
			check(not c.reads)
		if cmd=="M500":
			memory(c)
			check(c.read(0x40003000,"I")== (0xaaaa,) and c.read(E+0xc8,"4f")== (367,200,10,1000))
	check(c.read(0x2000cd94,"I")== (0,),"G333 sequence incomplete")
	check(c.dispatch("M501")[-1]=="Info:Configuration loaded from EEPROM.")
	check(c.read(0x20002040,"f")== (1,))
	check(listing(c.dispatch("G33 L0"))==saved)
	for cmd,state in [("M323",1),("M323 S0 P1",0),("M323 S1 P1",1)]:
		check(c.dispatch(cmd)==["Z correction "+("enabled" if state else "disabled")])
		check(c.read(D+0x28,"B")== (state,) and c.read(E+0x3dc,"H")== (state,))
		memory(c)
	check(c.dispatch("G33 X20")[0].startswith("Error:"))
	check(listing(c.dispatch("G33 L0"))==saved)
	check(not c.dispatch("G33 X0 Y0 Z0.2"))
	check(listing(c.dispatch("G33 L0"))=={**saved,(0,0):saved[0,0]+16})
	check(c.dispatch("G33 R0")==["Q5 reset"])
	check(listing(c.dispatch("G33 L0"))==dict.fromkeys(saved,0))
	check(c.reads==[0,sd.PARTITION,sd.FSINFO,sd.ROOT32,sd.FILE32])
	memory(c)
	print("PASS automatic menu command sequence, G333 service, G32, G33, M500/501, M323, edit and reset")
	return dict(commands=executed,survey=row,stack_bytes_written=c.depths)


def start_conditions():
	# A low start would let the unmodified planner combine the first XY
	# move with a Z lift. The automatic G333 sequence also owns the probe.
	for fault in ("zero","below","busy","mode","queue","disabled","unknown","negative","short","nan","infinite"):
		c = Controller(b"grid=5")
		if fault in ("zero","below"):
			c.dispatch("G1 Z0" if fault=="zero" else "G1 Z22.9875")
			check(c.read(D+0x94,"i")==((0,) if fault=="zero" else (1839,)))
		elif fault=="busy":
			c.dispatch("G333")
		elif fault in ("mode","queue"):
			c.cpu.mem_write(0x2000a622,b"\0" if fault=="mode" else b"\2")
		elif fault in ("disabled","unknown"):
			c.cpu.mem_write(0x2000a504,b"\0" if fault=="disabled" else b"\2")
		else:
			value = {"negative":-1.0,"short":2.05,"nan":math.nan,"infinite":math.inf}[fault]
			c.cpu.mem_write(E+0x328,pack("f",value))
		before = len(c.other_moves)
		check(c.dispatch("G33")==["Q5 setup error"],fault)
		check(c.events==[0x11c42,0x11c94,0x11cbe] and len(c.other_moves)==before)
		check(not c.m.start and not c.m.moves and not c.m.writes and not c.segments and not c.reads)
		check("Q5 grid=5" in c.dispatch("M115 S1"))
		if fault=="busy":
			check(c.generated()==["G28","G1 Z50","G1 X-80 Y-48","G30"])
	c = Controller(b"grid=5")
	for height in (18.0,18.5):
		c.cpu.mem_write(E+0x328,pack("f",height))
		for delta in (-1,0,1):
			c.cpu.mem_write(D+0x94,pack("i",round((height+5)*80)+delta))
			check(c.m.call("safe_start")==int(delta>=0))
	print("PASS low Z, guard thresholds, active G333, delta mode and invalid probe height")


def faults():
	# A rejected setup must leave the entire controller idle. A fault after
	# motion must report the fault and leave storage intact.
	for fault in ("invalid","disk","setup","early","missing","stuck","queue","height"):
		c = Controller(b"grid=11" if fault=="invalid" else b"grid=5",fail_sector=sd.FILE32 if fault=="disk" else None)
		c.fault = fault
		if fault=="setup":
			c.cpu.mem_write(q.MODE,b"\x02")
		old = bytes(c.m.nv)
		output = c.dispatch("G33")
		check(not c.m.writes and c.m.nv==old and 0x11ca4 not in c.events,fault)
		if fault in ("invalid","disk","setup"):
			check(not c.m.start and not c.m.moves and not c.other_moves and not c.segments)
			check(c.events==[0x11c42,0x11c94,0x11cbe] and len(output)==1 and "error" in output[0])
			check(c.read(D+0x28,"B")== (1,))
		else:
			check(c.m.start==c.m.end==1 and len(c.m.moves)==1 and 0x1a43a not in c.events)
			check({0x11c98,0x29b28,0x159a8}<=set(c.events),fault,c.events)
			check(not set(c.events)&{0x1c8a8,0x29ba8} and c.read(0x200024b8,"I")[0])
			check(any(s.startswith("fatal:G33 failed!") for s in output),fault,output)
			check(c.read(D+0x28,"B")== (0,))
	print("PASS configuration, disk and setup refusal before motion, five survey faults and latched error")


def queries():
	# A status request must leave the settings, active map and movement state alone.
	for name,data,extra in (
		("valid",b"grid=9\nrim=89",["Q5 rim=89 grid=9"]),
		("invalid",b"grid=11",["Q5: Q5.CFG error"]),
		("absent",None,["Q5: Q5.CFG absent","Q5 grid=10"]),
		("unregistered",None,["Q5: SD drive unavailable","Q5 grid=10"]),
		("error",b"grid=8",["Q5: Q5.CFG error"]),
	):
		c = Controller(data,fail_sector=sd.FILE32 if name=="error" else None)
		if name=="unregistered":
			check(c.m.call(0xb18c,1,0)==0)
		before = bytes(c.m.nv)
		regular = c.dispatch("M115")
		check(regular==c.dispatch("M115 S0")==c.dispatch("M115 S2") and not c.reads)
		check(c.dispatch("M115 S1")==regular[:1]+extra+regular[1:],name)
		check(c.dispatch("M115")==regular and bool(c.reads)==(name!="unregistered"))
		check(c.m.nv==before==c.cpu.mem_read(E,2048) and not c.m.writes)
		check(not c.m.start and not c.m.moves and not c.other_moves and not c.m.probes)
		check(c.read(D+0x28,"B")== (1,))
	print("PASS M115 S1 SD preview, no movement, EEPROM change or change to ordinary M115")


def tilted_beds():
	# Feed the same physical plane to G32 and to every transformed G33
	# contact. The remaining height should be its intercept, within rounding.
	rows = []
	for n,edge,heights in (
		(9,True,(-11,5,12)),(9,True,(0,0,45)),(10,False,(-25,29,-16)),(5,False,(12,12,12))
	):
		c = Controller(f"grid={n}\n".encode()+(b"rim=89\n" if edge else b""))
		c.dispatch("M500")
		a = (heights[1]-heights[0])/160
		b = (heights[2]-(heights[0]+heights[1])/2)/133
		d = heights[2]-85*b
		c.plane_height = c.m.surface = lambda x,y: round(a*x+b*y+d)
		c.dispatch("G32 S2")
		check(c.contacts==[(-80,-48),(80,-48),(0,85)] and c.read(D+0x94,"i")== (16800,))
		matrix = c.read(0x2000cd0c,"9f")
		check(matrix==c.read(E+0x34c,"9f"))
		saved = listing(c.dispatch("G33"))
		expected = positions(n,edge)
		check(set(saved)==set(expected) and len(c.contacts)==len(c.m.moves)==n*n)
		error = 0
		for (x,y),dest,contact in zip(expected,c.m.moves,c.contacts,strict=True):
			check(dest[:2]==contact)
			for i in range(3):
				projected = x*matrix[i]+y*matrix[3+i]+23*matrix[6+i]
				error = max(error,abs(projected-dest[i])*80)
		check(error<=0.502,error)
		peak = max(math.hypot(*p) for p in c.contacts)
		residual = max(abs(z-d) for z in saved.values())
		check(peak<=105 and residual<=1.01,peak,residual)
		memory(c)
		c.dispatch("M501")
		check(c.read(0x2000cd0c,"9f")==matrix and listing(c.dispatch("G33 L0"))==saved)
		rows.append(dict(grid=n,rim=89 if edge else None,heights_steps=heights,max_radius_mm=peak,
			transform_error_steps=error,intercept_steps=d,intercept_error_steps=residual))
	print("PASS G32 tilt, G33 rotated contacts, residuals and reload, largest radius",
		round(max(r["max_radius_mm"] for r in rows),4),"mm")
	return rows


def verify(directory):
	queries()
	start_conditions()
	automatic = cycle(automatic_commands(directory))
	faults()
	results = []
	for single in (False,True):
		for n in range(5,11):
			for edge in (False,True):
				data = f"grid={n}\n".encode()+(b"rim=89\n" if edge else b"")
				c = Controller(data,single)
				_,row = survey(c,n,edge)
				results.append(row)
	report = dict(image=c.m.report["output"],stock_config=CONFIG_SHA,automatic=automatic,
		surveys=results,tilted_beds=tilted_beds())
	OUT.mkdir(parents=True,exist_ok=True)
	(OUT/"leveling.json").write_text(json.dumps(report,indent="\t")+"\n",encoding="utf-8")
	print("PASS 24 surveys,",sum(r["nodes"] for r in results),"contacts and",
		sum(r["segments"] for r in results),"planner segments, both arithmetic modes")


if __name__=="__main__":
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("directory",type=Path)
	verify(parser.parse_args().directory)
