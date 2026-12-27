# /// script
# requires-python = ">=3.11"
# dependencies = ["pyelftools==0.32", "unicorn==2.1.4"]
# ///
"""Exercise F103 byte I/O and interrupt or drop each byte of a community map write."""
import json
from pathlib import Path
from community_test import IMAGE
import mesh_test as q
from mesh_test import Machine, ZERO, check, pack, E, ORIGIN, LAST
from mesh_build import base
import unicorn as un
from unicorn import arm_const as reg

INPUT = 0x20000100
DATA = pack("81h",*range(-40,41))
LAYOUT = 25

class Wire:
	"""Run both stock drivers. Model an EEPROM with a latched 11-bit address.

	The stock read first sends A0 + 2*bank and the byte offset. The repeated
	start then sends A1. Model an acknowledged device retaining the selected
	bank. The physical part and the actual electrical timing remain untested.
	"""
	def __init__(self,m):
		self.cpu=m.m
		self.nv=m.nv
		self.tx=[]
		self.reads=[]
		self.writes=[]
		self.bits=[]
		self.changes=[]
		self.sda=0x4221811c
		self.cpu.mem_map(0x40010000,0x1000)
		self.cpu.mem_map(0x42218000,0x1000)
		for a in [0xfcd0,0xfcfa,0xfd88,0xfdda,0xf842]:
			self.cpu.hook_add(un.UC_HOOK_CODE,self.observe,a,base+a,base+a)
	def observe(self,cpu,pc,size,ofs):
		r0=cpu.reg_read(reg.UC_ARM_REG_R0)
		if ofs==0xfcd0:
			check(not self.bits and 0<=r0<=255)
			self.tx.append(r0)
			self.bits=list((r0>>i)&1 for i in range(7,-1,-1))
			self.caller=cpu.reg_read(reg.UC_ARM_REG_LR)-base
		elif ofs==0xfcfa:
			check(self.bits.pop(0)==cpu.reg_read(reg.UC_ARM_REG_R4))
			if not self.bits and self.caller==0xfb3b:
				hi,lo,value=self.tx
				self.tx=[]
				address=(hi-0xa0)*128+lo
				check(0<=address<2048 and not hi&1)
				self.writes.append((address,value))
				self.nv[address]=value
				self.changes.append(bytes(self.nv))
		elif ofs==0xfd88:
			hi,lo,request=self.tx
			self.tx=[]
			address=(hi-0xa0)*128+lo
			check(0<=address<2048 and not hi&1 and request==0xa1)
			self.reads.append(address)
			self.byte=self.nv[address]
		elif ofs==0xfdda:
			# Supply one bit immediately before each stock SDA sample.
			bit=cpu.reg_read(reg.UC_ARM_REG_R4)-1
			cpu.mem_write(self.sda,pack('I',(self.byte>>bit)&1))
		elif ofs==0xf842:
			check(r0==self.byte)
			cpu.mem_write(self.sda,pack('I',0))


def execute(m,entry,end,*args):
	cpu=m.m
	sp=0x2000f690
	cpu.reg_write(reg.UC_ARM_REG_SP,sp)
	cpu.reg_write(reg.UC_ARM_REG_LR,q.END|1)
	for i,v in enumerate(args):cpu.reg_write(reg.UC_ARM_REG_R0+i,v)
	cpu.emu_start(entry|1,end,count=180000000)
	check(cpu.reg_read(reg.UC_ARM_REG_PC)==end and cpu.reg_read(reg.UC_ARM_REG_SP)==sp)
	return cpu.reg_read(reg.UC_ARM_REG_R0)


class Drop:
	"""Replay a missing byte quickly, using the order verified by Wire."""
	def __init__(self,m,drop):
		self.count=0
		self.lost=False
		self.nv=m.nv
		self.drop=drop
		for off in [0xf8c4,0xf480]:
			m.m.hook_add(un.UC_HOOK_CODE,self.access,off,base+off,base+off)
	def access(self,cpu,pc,size,off):
		i,buf,n=[cpu.reg_read(reg.UC_ARM_REG_R0+k) for k in range(3)]
		check(ORIGIN<=i<i+n<=LAST)
		if off==0xf480:
			cpu.mem_write(buf,bytes(self.nv[i:i+n]))
		else:
			for addr,value in enumerate(cpu.mem_read(buf,n),i):
				self.count+=1
				if self.count==self.drop:
					self.lost=self.nv[addr]!=value
				else:
					self.nv[addr]=value
		cpu.reg_write(reg.UC_ARM_REG_R0,0)
		cpu.reg_write(reg.UC_ARM_REG_PC,cpu.reg_read(reg.UC_ARM_REG_LR))


def starts():
	from mesh_build import source
	import grid10
	yield "empty",bytes(2048)
	yield "erased",bytes(ORIGIN)+b"\xff"*(LAST-ORIGIN)+bytes(2048-LAST)
	for image in (source[0],grid10.IMAGE):
		m=Machine(image)
		check(m.survey()==1)
		yield image[3],bytes(m.nv)


def boot():
	# Distinct bytes across every 256-byte boundary reveal a wrong bank model.
	nv=bytes((17*i+i//256+34)&255 for i in range(2048))
	m=Machine(IMAGE,nv,simulate_probe=False)
	wire=Wire(m)
	m.m.mem_write(E,bytes(2048))
	execute(m,base+0x22974,base+0x229f2)
	check(m.m.mem_read(E,2048)==nv and wire.reads==list(range(2048)) and not wire.writes)
	# Exercise the stock settings sum, including both boundaries and the skip byte.
	for i in (0x67,0x68,0x69,0x44b,0x44c,ORIGIN,LAST-1):
		data=bytearray(nv)
		data[i]^=7
		m.m.mem_write(E,bytes(data))
		check(m.call(0x37db0+0x7c)==(sum(data[:0x44c])-data[0x68])&255)
	print("PASS original eight-bank boot read, 2,048 bytes, GPIO transmit and receive bits and settings sum")


def store(m):
	m.m.mem_write(INPUT,DATA)
	return m.call("storemap",INPUT,LAYOUT)


def verify_save(label,start):
	m=Machine(IMAGE,start,simulate_probe=False)
	wire=Wire(m)
	m.m.mem_write(INPUT,DATA)
	check(execute(m,m.report["symbols"]["storemap"],q.END,INPUT,LAYOUT)==1)
	sequence=[ORIGIN,ORIGIN+1,ORIGIN+2,ORIGIN+3,*range(ORIGIN+4,LAST),ORIGIN+2,ORIGIN+3,ORIGIN,ORIGIN+1]
	check([i for i,v in wire.writes]==sequence)
	check(wire.reads==list(range(ORIGIN,LAST))+sequence)
	check(m.nv[:ORIGIN]==start[:ORIGIN] and m.nv[LAST:]==start[LAST:])
	check(m.m.mem_read(E+ORIGIN,LAST-ORIGIN)==m.nv[ORIGIN:LAST])
	check(m.call("valid")==1)
	# Reload all banks using the actual sequence from main. Do not copy the slot directly.
	wire.reads.clear()
	m.m.mem_write(E,bytes(2048))
	execute(m,base+0x22974,base+0x229f2)
	check(m.m.mem_read(E,2048)==m.nv and m.call("valid")==1)
	check([m.call("sample_at",i) for i in range(81)]==list(range(-40,41)))
	# At each possible interruption a partial record must provide no correction.
	# Each distinct interrupted marker must permit a complete new calibration.
	reader=Machine(IMAGE,start,simulate_probe=False)
	recovered=set()
	for count,nv in enumerate(wire.changes,1):
		reader.m.mem_write(E+ORIGIN,nv[ORIGIN:LAST])
		check(reader.call("valid")==int(count==len(sequence)),label,count)
		check(reader.call("ready")==1,label,count)
		if count<len(sequence):
			check(not reader.z(-89*80,0),label,count)
			tag=nv[ORIGIN:ORIGIN+2]
			if tag not in recovered:
				retry=Machine(IMAGE,nv)
				check(store(retry)==1 and retry.nv==m.nv,label,count)
				recovered.add(tag)
	# Run the ARM writer again for each lost byte. A loss is observable only
	# when the new byte differs from the original stored value.
	io=Drop(reader,0)
	lost=0
	for index in range(1,len(sequence)+1):
		reader.nv[:]=start
		reader.m.mem_write(E+ORIGIN,start[ORIGIN:LAST])
		io.count,io.lost,io.drop=0,False,index
		ok=store(reader)
		lost+=int(io.lost)
		check(ok==int(not io.lost),label,index,io.lost,ok)
		reader.m.mem_write(E+ORIGIN,bytes(reader.nv[ORIGIN:LAST]))
		check(reader.call("valid")==ok and reader.call("ready")==1,label,index)
		if not ok:
			check(not reader.z(-89*80,0))
		else:
			check(reader.nv==m.nv)
	return dict(start=label,bytes_written=len(sequence),bytes_read=196,interrupted=len(sequence)-1,
		missing_bytes=len(sequence),detected_changes=lost,markers=sorted(t.hex() for t in recovered))


def verify():
	q.MODE=0x2000a44c
	boot()
	results=[verify_save(label,start) for label,start in starts()]
	m=Machine(IMAGE)
	for marker in (0x390a,0x910a,0xa159,0xa151,0x000a,0xff0a,0xa100,0xa1ff,0x770a,0xa177):
		m.m.mem_write(E+ORIGIN,pack("HH",marker,1234))
		check(not m.call("ready") and not m.call("valid"),hex(marker))
	output=Path("build/community/eeprom.json")
	output.parent.mkdir(parents=True,exist_ok=True)
	output.write_text(json.dumps(dict(image=m.report["output"],cases=results),indent="\t")+"\n",encoding="utf-8")
	print("PASS four EEPROM sources, 396 interrupted states, four commits and 400 single-byte losses")


if __name__=="__main__":
	verify()
