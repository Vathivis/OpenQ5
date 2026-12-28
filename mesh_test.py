"""Run Q5 ARM instructions against a simulated bed, EEPROM, movement queue and serial console."""
from mesh_build import *
import unicorn as un
from unicorn.arm_const import *
import math,random
def pack(fmt,*args):
	return struct.pack('<'+fmt,*args)
def bits(f):
	return struct.unpack('<I',pack('f',f))[0]
def asfloat(n):
	return struct.unpack('<f',pack('I',n))[0]
E=0x20009a28
D=0x20001f18
S=0x2000fb00
END=0x080ff000
ZERO=bytes(2048)
ORIGIN=0x4e0
LAST=0x540
def check(v,*msg):
	if not v: raise AssertionError(msg)

class Machine:
	def __init__(self,info,nv=ZERO,*,simulate_probe=True,original=None,program=None):
		self.info=info
		self.f4=info[3]=="F407"
		self.offset=info[2]
		self.label=info[3]
		self.nv=bytearray(nv)
		if program is not None:
			check(not simulate_probe and original is None and info==source[0],"Expected rebuilt F103 code only")
		elif original is None:
			self.binary=Path(self.label+'.candidate').read_bytes()
			self.report=json.loads(Path(self.label+'.json').read_text(encoding='utf-8'))
		else:
			check(not simulate_probe and info==source[0],"Expected the original F103 application")
			self.binary=original
			self.report=dict(output=info[1],symbols={})
		if program is None:
			check(sha(self.binary)==self.report['output'])
		m=self.m=un.Uc(un.UC_ARCH_ARM,un.UC_MODE_THUMB|un.UC_MODE_MCLASS)
		m.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M4 if self.f4 else UC_CPU_ARM_CORTEX_M3)
		if self.f4:
			m.reg_write(UC_ARM_REG_C1_C0_2,0xf00000)
			m.reg_write(UC_ARM_REG_FPEXC,0x40000000)
		self.entries = None
		if program is not None:
			# This machine has no stock flash. Direct fixture calls must resolve to C.
			self.entries = program(m)
		else:
			m.mem_map(0x08000000,1024*1024)
			m.mem_write(f4base if self.f4 else base,self.binary)
			m.mem_protect(0x08000000,1024*1024,un.UC_PROT_READ|un.UC_PROT_EXEC)
			if not self.f4:
				# Keep the vector table and the opaque archive prefix non-executable.
				m.mem_protect(base,0x8000,un.UC_PROT_READ)
		m.mem_map(0x20000000,65536)
		m.mem_write(E,bytes(nv))
		if self.f4:
			m.mem_write(0x2000b93c,pack('3f',80,80,80))
			m.mem_write(0x20000908,pack('3f',1/80,1/80,1/80))
		else:
			m.mem_write(D+0x2c,pack('7f',80,80,80,1/80,1/80,1/80,1/80))
		m.mem_write(D+8,pack('ii',3400,6800))
		m.mem_write(D+0x20,pack('iiB',80,800,1))
		m.mem_write(E+0x328,pack('f',18.5))
		m.mem_write(E+0x348,pack('f',15.0))
		m.mem_write(MODE,b'\3')
		m.mem_write(0x2000a622,b'\1')
		if not self.f4: m.mem_write(0x2000a504,b'\1')
		self.start,self.end,self.fail,self.bad,self.drop=0,0,0,0,0
		self.queue_error=0
		self.snapshots=[]
		self.probes=[]
		self.moves=[]
		self.lines=[]
		self.messages=[]
		self.writes=[]
		if self.f4:
			targets=[0x1790c,0x27d64,0x17704,0x27f5c,0x27e66,0x28acc,0x1de6a,0x1de58,0x1de44,0x1df3a,0x1df12,0x21a92,0x21abe]
		else:
			targets=[0x3496c,0x348a8,0x33ff0,0x1eb1c,0x1d43c,0x3419c,0x340c6,0x34dec,0x23468,0x233d6,0x23344,0x232ae,0x23790,0x23724,0xf480,0xf8c4]
		if not simulate_probe:
			# Motion replay must execute the real queue, never a successful probe stub.
			return
		if self.label=="build/F103-community":
			m.mem_write(D+0x94,pack('i',210*80))
		for ofs in targets:
			a=f4base+ofs if self.f4 else address(ofs,self.offset)
			m.hook_add(un.UC_HOOK_CODE,self.runhook,ofs,a,a)
	def runhook(self,m,pc,size,ofs):
		r0,r1,r2=[m.reg_read(n) for n in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2)]
		res=0
		if ofs in [0xf8c4,0x21abe]:
			check(ORIGIN<=r0 and r0+r2<=LAST or (r0,r2) in [(0x3dc,2),(0x68,1)],'unexpected NV write',r0,r2)
			self.writes.append((r0,r2))
			if len(self.writes)!=self.drop:
				self.nv[r0:r0+r2]=m.mem_read(r1,r2)
			self.snapshots.append(bytes(self.nv))
		elif ofs in [0xf480,0x21a92]:
			check(ORIGIN<=r0 and r0+r2<=LAST or r0 in [0x3dc,0x68],r0,r2)
			m.mem_write(r1,bytes(self.nv[r0:r0+r2]))
		elif ofs in [0x23468,0x233d6,0x23344,0x232ae,0x1de6a,0x1de58,0x1de44]:
			self.messages.append(bytes(m.mem_read(r0,60)).split(b'\0')[0].decode('ascii','replace'))
		elif ofs in [0x1df3a,0x1df12]:
			self.lines.append((bytes(m.mem_read(r0,10)).split(b'\0')[0],asfloat(m.reg_read(UC_ARM_REG_S0)),r1))
		elif ofs in [0x23790,0x23724]:
			self.lines.append((bytes(m.mem_read(r0,10)).split(b'\0')[0],asfloat(r1),r2))
		elif ofs in [0x33ff0,0x27d64]:
			self.start+=1
		elif ofs in [0x340c6,0x27e66]:
			self.end+=1
		elif ofs==0x17704:
			self.moves.append(tuple(asfloat(m.reg_read(k)) for k in (UC_ARM_REG_S0,UC_ARM_REG_S1,UC_ARM_REG_S2)))
			res=1
		elif ofs in [0x1eb1c,0x1d43c]:
			x,y,z=struct.unpack('<iii',m.mem_read(D+0x9c,12))
			self.moves.append((x/80,y/80,z/80))
			res=int(len(self.moves)!=self.queue_error)
		elif ofs in [0x3419c,0x27f5c]:
			x,y,z=self.moves[-1]
			self.probes.append((x,y))
			check(abs(z-23.5)<0.02,'unexpected probe height',z)
			res=bits(23.5-self.surface(x,y)/80)
			if self.fail==len(self.probes): res=0xc45e0000
			if self.bad==len(self.probes): res=bits(12)
			if self.f4: m.reg_write(UC_ARM_REG_S0,res)
		m.reg_write(UC_ARM_REG_R0,res)
		m.reg_write(UC_ARM_REG_PC,m.reg_read(UC_ARM_REG_LR))
	def surface(self,x,y):
		return 2*x//19-y//19+3
	def call(self,ofs,*args,until=None):
		m=self.m
		entry=(f4base+ofs if self.f4 else address(ofs,self.offset)) if isinstance(ofs,int) else self.report['symbols'][ofs]
		if self.entries is not None:
			entry = self.entries[entry]
		stop=until or END
		m.reg_write(UC_ARM_REG_SP,S)
		m.reg_write(UC_ARM_REG_LR,END|1)
		saved=list(range(UC_ARM_REG_R4,UC_ARM_REG_R11+1))
		for k in saved: m.reg_write(k,0x11000000+k)
		if self.f4 and ofs in [0x1a344,0x19a5a]:
			for k,n in enumerate(args[-3:]): m.reg_write(UC_ARM_REG_S0+k,n)
			m.reg_write(UC_ARM_REG_R0,D)
		else:
			for k,n in enumerate(args): m.reg_write(UC_ARM_REG_R0+k,n&0xffffffff)
		try:
			m.emu_start(entry|1,stop,count=1500000)
		except Exception:
			print('PC,LR,SP',*[hex(m.reg_read(k)) for k in [UC_ARM_REG_PC,UC_ARM_REG_LR,UC_ARM_REG_SP]])
			raise
		check(m.reg_read(UC_ARM_REG_PC)==stop and m.reg_read(UC_ARM_REG_SP)==S,hex(m.reg_read(UC_ARM_REG_PC)),self.messages[-2:])
		check(all(m.reg_read(k)==0x11000000+k for k in saved),'saved register changed')
		return struct.unpack('<i',pack('I',m.reg_read(UC_ARM_REG_R0)))[0]
	def read(self,xy_digits=2):
		self.lines.clear()
		if self.f4: self.call(0x148ca,D,until=f4base+0x148ce)
		else: self.call(0x11c4c,D,until=base+0x11c50)
		points={}
		for i in range(0,len(self.lines),3):
			x,y,z=self.lines[i:i+3]
			check((x[0],y[0],z[0],x[2],y[2],z[2])==(b'G33 X',b' Y',b' Z',xy_digits,xy_digits,3))
			xy=(x[1],y[1])
			if xy_digits==4:
				xy=tuple(round(value,4) for value in xy)
			points[xy]=round(z[1]*80)
		check(len(self.lines)==len(points)*3)
		return points
	def survey(self):
		if self.f4: return self.call(0x14958,until=f4base+0x1495c)
		return self.call(0x197ba)
	def z(self,x,y,h=0):
		return self.call(0x1a190 if self.f4 else 0x1a5b0,D,x,y,h)

def ref_interp(values,x,y):
	x=max(0,min(12160,x+6080))
	y=max(0,min(12160,y+6080))
	i=min(7,x//1520)
	j=min(7,y//1520)
	k=j*9+i
	def lerp(a,b,f):
		return a+int((b-a)*f/1520)
	return lerp(lerp(values[k],values[k+1],x-i*1520),lerp(values[k+9],values[k+10],x-i*1520),y-j*1520)

def main(info, directory=None):
	global D,E,MODE
	f4=info[3]=='F407'
	D,E,MODE=(0x2000b9c0,0x20007fdc,0x20008a00) if f4 else (0x20001f18,0x20009a28,0x2000a44c)
	print('Testing',info[3])
	directory=directory or Path(sys.argv[1])
	raw=stock(directory,info)
	initial=bytearray(ZERO)
	initial[0x546:0x5aa]=pack('25i',*range(-10,15))
	initial[0x540:0x546]=b'BEFORE'
	initial[0x4de:0x4e0]=b'OK'
	initial[0x5aa:0x5b4]=b'0123456789'
	m=Machine(info,initial)
	version=0x4bc88 if f4 else 0x6926c
	dev=info[3]=='build/F103-dev'
	label=b'VERSION: 2.7\0' if dev else b'VERSION: 2.6\0'
	check(m.binary[version:version+13]==label and (not f4 or len(m.binary)%8==0))
	if dev:
		raw=Path('F103.candidate').read_bytes()
		check(sha(raw)==m.report['input'])
		spans=[(name,off,n,n) for name,off,n in m.report['changes']]
	else:
		spans=m.report['spans']
	diff=bytearray(len(m.binary))
	for name,off,n,limit in spans:
		start=int(off,16)
		check(start+n<=len(diff) and n<=limit and sum(diff[start:start+n])==0)
		diff[start:start+n]=bytes([1])*n
	if dev:
		check(len(raw)<len(m.binary)<=0x73800 and all(diff[len(raw):]),'Unexpected test extension')
	elif f4:
		check(len(raw)<len(m.binary)<0x58000 and m.binary[len(raw):0x55ab0]==b'\xff'*8)
		check(all(diff[len(raw)+8:]),'Untracked F407 bytes')
	else:
		check(len(raw)==len(m.binary))
	check(all(diff[k] or a==b for k,(a,b) in enumerate(zip(raw,m.binary))),'Untracked changes')
	if f4: m.call(0x15ece,until=f4base+0x15ed6)
	else: m.call(0x139c0,until=base+0x139c8)
	identity='2.7-TEST9-F103' if dev else '2.6-GRID9-'+info[3]
	check(m.messages==['FIRMWARE_NAME:Robin Q5-'+identity],m.messages)
	print('PASS',m.messages[0])
	buf=0x20000000 if f4 else 0x20001974
	m.m.mem_write(buf, b'?'*201)
	if f4: m.call(0x41f54,buf,0x13fc,201,until=f4base+0x41f58)
	else: m.call(0x53da2,buf,0x111a,201,until=base+0x53d2a)
	check(m.m.mem_read(buf,201)==label+b'?'*188 and not m.writes)
	print('PASS About screen gets',label[:-1].decode(),'without a settings import')
	check(m.read()[(0,0)]==2 and m.z(0,0)==2,'legacy fallback')
	expected=[(x,y) for y in range(76,-77,-19) for x in range(-76,77,19) if math.hypot(x,y)<=95]
	check(m.survey()==1 and m.probes==expected and len(expected)==77,m.probes[:3],m.messages[-4:])
	check(m.start==1 and m.end==1 and len(m.moves)==77)
	points=m.read()
	check(len(points)==81 and len(m.writes)==52 and all(p[0] in [0x68,0x3dc] or ORIGIN<=p[0]<LAST for p in m.writes))
	check(m.nv[LAST:]==initial[LAST:] and m.nv[0x3de:ORIGIN]==initial[0x3de:ORIGIN])
	for x in range(-76,77,19):
		for y in range(-76,77,19):
			check(points[x,y]==m.surface(x,y)==m.z(x*80,y*80),'node',x,y,points[x,y],m.z(x*80,y*80))
	print('PASS 77 probe targets, max radius 95 mm, 81 nodes including four extrapolations, saved settings boundaries')
	restored=Machine(info,m.nv)
	check(restored.read()==points and restored.z(0,0)==3)
	check(restored.z(0,0,800)==0 and restored.z(0,0,900)==0 and restored.z(0,0,440)==1)
	restored.m.mem_write(D+0x28,b'\0')
	check(restored.z(0,0)==0)
	restored.m.mem_write(D+0x28,b'\1')
	restored.m.mem_write(0x20000902 if f4 else D+0x10c,b'\x40')
	check(restored.z(0,0)==0)
	print('PASS simulated reload, stock 5x5 before calibration, Z fade and disable controls')
	for i,nv in enumerate(m.snapshots[:50]):
		tmp=Machine(info,nv)
		if i<49:
			check(tmp.call('valid')==0 and tmp.z(0,0)==0 and not tmp.read(),'unfinished map',i)
		else:
			check(tmp.read()==points)
	erased=bytearray(initial)
	erased[ORIGIN:LAST]=b'\xff'*(LAST-ORIGIN)
	local=Machine(info,erased)
	local.surface=lambda x,y: -24 if (x,y)==(-57,-38) else 0
	check(local.survey()==1)
	profile=Machine(info,local.nv)
	check(profile.z(-57*80,-38*80)==-24 and profile.z(-38*80,-38*80)==0)
	# Integer interpolation truncates each division towards zero.
	local_expected=int((-24+int(24*5/19))*13/19)
	check(profile.z(-52*80,-44*80)==local_expected,'off-node local correction',profile.z(-52*80,-44*80))
	print('PASS erased region and a simulated local depression near the affected area')
	for action,at in [('fail',1),('fail',38),('fail',77),('bad',15),('queue_error',7)]:
		if f4 and action=='queue_error':continue
		tmp=Machine(info,m.nv)
		setattr(tmp,action,at)
		check(tmp.survey()==0 and not tmp.writes and tmp.read()==points and tmp.end==1 and len(tmp.moves)==at,action,at,tmp.messages[-3:])
	print('PASS interrupted saves after each of 50 whole-word writes, probe errors' + ('' if f4 else ' and rejected moves'))
	for at in (1,2,43,49,50):
		tmp=Machine(info,initial)
		tmp.drop=at
		if at==43: tmp.surface=lambda x,y:-34
		check(tmp.survey()==0 and not tmp.call('valid'),'bad write',at,tmp.writes[-2:])
	tmp=Machine(info,m.nv)
	tmp.m.mem_write(E+ORIGIN+4,b'\xee')
	check(tmp.call('valid')==0 and tmp.z(0,0)==0 and not tmp.read())
	tmp=Machine(info)
	tmp.m.mem_write(E+ORIGIN+17,b'X')
	check(tmp.survey()==0 and not tmp.writes and not tmp.moves)
	tmp=Machine(info)
	tmp.nv[ORIGIN+18]=5
	check(tmp.survey()==0 and not tmp.writes)
	for loc,wrong in [(MODE,b'\2'),(0x2000b944 if f4 else D+0x34,pack('f',100)),(E+0x320,pack('f',1)),(E+0x324,pack('f',-1))]:
		tmp=Machine(info)
		tmp.m.mem_write(loc,wrong)
		check(tmp.survey()==0 and not tmp.writes and not tmp.moves)
	print('PASS failed write readback, bad map, occupied storage, stale mirror, wrong type, wrong steps/mm and nonzero XY probe offsets')
	tmp=Machine(info,m.nv)
	tmp.call(0x1a344 if f4 else 0x1a720,D,bits(-76),bits(76),bits(-0.25))
	check(tmp.read()[(-76,76)]==points[(-76,76)]-20)
	tmp.call(0x19a5a if f4 else 0x19678,bits(76),bits(-76),bits(0.25))
	check(tmp.read()[(76,-76)]==points[(76,-76)]+20)
	if f4: tmp.call(0x148e0,D,until=f4base+0x148e4)
	else: tmp.call(0x11c5c,D,until=base+0x11c60)
	check(len(tmp.read())==81 and all(v==0 for v in tmp.read().values()))
	print('PASS G33 XYZ and manual adjustment at opposite corners, reset of all 81 values')
	rng=random.Random(938)
	vals=[rng.randint(-160,160) for _ in range(81)]
	vals[:11]=[-160,-129,-128,-127,-1,0,1,127,128,129,160]
	tmp.m.mem_write(0x20000100,pack('81h',*vals))
	check(tmp.call('storemap',0x20000100)==1)
	tmp=Machine(info,tmp.nv)
	for i,v in enumerate(vals):
		check(tmp.call('sample_at',i)==v,i,v)
	for i in range(512):
		x,y=rng.randint(-8000,8000),rng.randint(-8000,8000)
		expected_z=ref_interp(vals,x,y)
		check(tmp.z(x,y)==expected_z,x,y,tmp.z(x,y),expected_z)
	print('PASS 9-bit signed storage and 512 independent interpolation checks, including edges')
if __name__=='__main__':
	for info in source: main(info)
