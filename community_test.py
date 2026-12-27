"""Offline acceptance checks for the F103 configurable survey."""
import math
from pathlib import Path
import random

import mesh_test as q
from mesh_test import Machine, ZERO, ORIGIN, LAST, bits, check, pack
from mesh_build import base, sha, source
from gcode_replay import Interpreter, commands, compare, FIXTURE
import grid10
import patches

IMAGE = (*source[0][:3], patches.NAME)
RAM = 0x20000100


def image_check(raw):
	m = Machine(IMAGE)
	seen = bytearray(len(m.binary))
	for name, offset, size, capacity in m.report['spans']:
		start = int(offset, 16)
		stop = start+size
		check(0x8000 <= start < stop <= len(seen) and size <= capacity and not any(seen[start:stop]), name)
		seen[start:stop] = bytes([1])*size
	check(m.report['input'] == sha(raw) and len(raw) == 0x73412)
	check(len(raw) < len(seen) <= patches.LIMIT and not len(seen)%8)
	check(len(seen)<=Path(grid10.IMAGE[3]+".candidate").stat().st_size,
		"Community image exceeds the verified GRID10 length")
	check(all(seen[len(raw):]) and all(a == b or seen[i] for i,(a,b) in enumerate(zip(raw,m.binary))))
	for label, off in patches.FILE_API.items():
		check(m.report['symbols'][label] == base+off)
	m.call(0x139c0, until=base+0x139c8)
	check(m.messages == ['FIRMWARE_NAME:Robin Q5-2.8-CFG-F103'])
	m.call(0x53da2, 0x20001974, 0x111a, 201, until=base+0x53d2a)
	check(m.m.mem_read(0x20001974,13) == b'VERSION: 2.8\0' and not m.writes)
	print("PASS image boundaries, original prefix, file API addresses, M115 and About")


def legacy_output(raw):
	rng = random.Random(2533)
	for mode in (0,1,2,3):
		for blank in (0,255):
			nv = bytearray(ZERO)
			nv[ORIGIN:LAST] = bytes([blank])*(LAST-ORIGIN)
			nv[0x546:0x5aa] = pack("25i",*(rng.randrange(-150000,150000) for _ in range(25)))
			results = []
			for original in (True,False):
				m = Machine(IMAGE,nv)
				if original:
					m.m.mem_write(base,raw)
				m.m.mem_write(q.MODE,bytes([mode]))
				m.m.mem_write(q.D+8,pack("6i",3791,7501,3829,-7777,4123,-8000))
				m.m.mem_write(q.D+0x3c,pack("3f",1/77.3,1/82.4,1/79.5))
				m.call(0x11c4c,q.D,until=base+0x11c50)
				check(len(m.lines)==75 and not m.writes and not m.moves)
				results.append([(label,bits(value),places) for label,value,places in m.lines])
			check(results[0]==results[1],mode,blank,[(a,b) for a,b in zip(*results) if a!=b][:3])
	print("PASS original and replacement 5x5 report, all fields, both blank markers and four drive modes")


def coordinate_bits(x,y,n,edge):
	"""Compute the expected single-precision X coordinate without firmware code."""
	unit = q.asfloat(bits(1/80))
	i,j = 2*x-n+1,2*y-n+1
	k = max(abs(i),abs(j))
	r,d = (7120,n-3) if edge and k<n-1 else (7600,n-1)
	steps = math.isqrt((i*k*r)**2 // (d*d*(i*i+j*j) or 1))
	return bits(unit*(-steps if i<0 else steps))


def coordinates():
	m = Machine(IMAGE)
	count = 0
	for n in range(5,11):
		for edge in (False,True):
			for y in range(n):
				for x in range(n):
					actual = m.call("coord",x,y,n+16*edge)
					check(actual&0xffffffff == coordinate_bits(x,y,n,edge),n,edge,x,y)
					count += 1
	print(f"PASS {count} ARM coordinates against integer square root, exact float bits")


def parse(m, data):
	m.m.mem_write(RAM, data)
	return m.call("parse_config", RAM, len(data))


def config_check():
	m = Machine(IMAGE)
	for sep in [b"\n", b"\r\n"]:
		check(parse(m, sep.join([b"rim=89", b"grid=9"])) == 25)
		check(parse(m, b"grid=10"+sep) == 10)
	for bad in [b"", b"grid=", b"grid=0", b"grid=4", b"grid=11", b"grid=-1", b"grid=000123456",
			b"grid=9\r", b"grid=10\x00", b"grid=10\ngrid=9", b"grid=9\nrim=89\nrim=89",
			b"grid=7\nrim=96", b"grid=9\nother=1", b"rim=89", b"grid="+b"0"*59+b"9"]:
		check(not parse(m,bad), bad)
	check(not m.moves and not m.writes)
	print("PASS ARM config parser, CRLF, missing, duplicate, unsupported, oversized and invalid settings")


def positions(n, edge):
	# Independent real-number projection, in physical probe order.
	points = []
	for j in range(n-1,-n,-2):
		for i in range(1-n,n,2):
			ring = max(abs(i),abs(j))
			r = 89*ring/(n-3) if edge and ring<n-1 else 95*ring/(n-1)
			k = r*80/(math.hypot(i,j) or 1)
			points.append((math.trunc(i*k)/80, math.trunc(j*k)/80))
	return points


def reference(z,x,y,n,edge):
	r = min(math.isqrt(x*x+y*y),7600)
	half = (n-1)*64
	if edge and r >= 7598:
		t = half
	elif edge and r >= 7120:
		t = half-128+(r-7120)*128/480
	elif edge:
		t = r*(half-128)/7120
	else:
		t = r*half/7600
	span = math.floor(t+0.5)
	def axis(a):
		d = math.floor(abs(a)*span/max(abs(x),abs(y),1)+0.5)
		return (half+(-d if a<0 else d))/128
	u,v = axis(x),axis(y)
	i,j = min(n-2,int(u)),min(n-2,int(v))
	def lerp(a,b,f):
		return math.floor((1-f)*a+f*b+0.5)
	def row(k):
		return lerp(z[k],z[k+1],u-i)
	k = j*n+i
	return lerp(row(k),row(k+n),v-j)


def values():
	rng = random.Random(26128)
	for n in range(5,11):
		for edge in (False,True):
			layout = n+16*edge
			points = positions(n,edge)
			check(len(set(points)) == n*n and max(math.hypot(*p) for p in points) <= 95)
			for limit in (63,126,160):
				z = [-limit,limit]+[rng.randint(-limit,limit) for _ in range(n*n-2)]
				m = Machine(IMAGE)
				m.m.mem_write(RAM,pack(f"{n*n}h",*z))
				check(m.call("storemap",RAM,layout))
				m = Machine(IMAGE,m.nv)
				check(m.call("valid"))
				samples = [m.call("sample_at",i) for i in range(n*n)]
				check(all(abs(a-b) <= int(limit>63) for a,b in zip(z,samples)))
				for k,(x,y) in enumerate(points):
					expected = samples[(n-1-k//n)*n+k%n]
					check(m.z(round(x*80),round(y*80),28) == expected, n,edge,x,y,expected)
				for x,y in [(0,0),(-7168,-32),(7600,0),(0,8000),(-7120,0)]+[
						(rng.randint(-8000,8000),rng.randint(-8000,8000)) for _ in range(96)]:
					check(m.z(x,y,28) == reference(samples,x,y,n,edge), n,edge,x,y)
	m = Machine(IMAGE)
	for layout in [0,4,11,15,16,27,42,255]:
		check(not m.call("storemap",RAM,layout) and not m.writes)
	m.m.mem_write(RAM,pack("100h",*([0]*99+[161])))
	check(not m.call("storemap",RAM,10) and not m.writes)
	print("PASS 12 layouts, all nodes, three scales and 3,636 independent interpolation checks")


def motion(raw):
	lines = list(commands(FIXTURE))
	for single in (False,True):
		for old, layout in [(source[0],0),(grid10.IMAGE,10),(grid10.IMAGE,25)]:
			writer = Machine(old)
			writer.surface = lambda x,y: 4 if layout==25 else 2*x//19-y//19+3
			check(writer.survey() == 1)
			nv = writer.nv
			if layout==25:
				m = Machine(IMAGE)
				m.m.mem_write(RAM,pack('81h',*([4]*81)))
				check(m.call('storemap',RAM,layout))
				nv = m.nv
			a = Interpreter("old",raw,writer.nv,single,image=old)
			b = Interpreter("new",raw,nv,single,image=IMAGE)
			for i,cmd in lines:
				compare(a.run(i,cmd),b.run(i,cmd),"matching calibrations")
	print("PASS GRID9, GRID10 and flat edge grid, identical queued motion in both arithmetic modes")


def card(data, nv=ZERO):
	from sd_fixture import attach
	m = Machine(IMAGE,nv)
	attach(m,data)
	return m


def surveys():
	seed = bytearray(ZERO)
	seed[ORIGIN-2:ORIGIN] = b'OK'
	seed[LAST:LAST+6] = b'BEFORE'
	seed[0x546:0x5aa] = pack('25i',*range(-10,15))
	m = Machine(IMAGE,seed)
	check(m.read()[(0,0)] == m.z(0,0) == 2)
	for n in range(5,11):
		for edge in (False,True):
			data = f"grid={n}\r\n".encode()+(b"rim=89\r\n" if edge else b"")
			m = card(data,seed)
			target = positions(n,edge)
			check(m.survey()==1 and m.probes==target and m.start==m.end==1,n,edge,m.messages)
			check(len(m.moves)==n*n and len(m.writes)==52)
			check(m.nv[LAST:]==seed[LAST:] and m.nv[0x3de:ORIGIN]==seed[0x3de:ORIGIN])
			expected = {p:m.surface(*p) for p in target}
			check(m.read(4)==expected)
			reload = Machine(IMAGE,m.nv)
			check(reload.read(4)==expected)
			for (x,y),z in expected.items():
				check(reload.z(round(x*80),round(y*80),28)==z,n,edge,x,y)
			x,y = target[-1]
			reload.call(0x1a720,q.D,bits(x),bits(y),bits(.25))
			check(reload.read(4)=={**expected,(x,y):expected[x,y]+20})
			reload.call(0x19678,bits(x),bits(y),bits(-.25))
			check(reload.read(4)==expected)
			reload.call(0x11c5c,q.D,until=base+0x11c60)
			check(reload.read(4)==dict.fromkeys(target,0))
	print("PASS all 12 SD surveys, measured coordinates, reset, edit, EEPROM bounds and reload")


def failures():
	from sd_fixture import attach, FILE32
	old = Machine(grid10.IMAGE)
	check(old.survey()==1)
	for bad in [b'',b'grid=4',b'grid=11',b'grid=8\nrim=90',b'grid=5\n'+b' '*60]:
		m = card(bad,old.nv)
		check(m.survey()==0 and not m.start and not m.moves and not m.writes and m.nv==old.nv)
	for failure, at in [('fail',1),('queue_error',81),('bad',41)]:
		m = card(b"grid=9\nrim=89",old.nv)
		setattr(m,failure,at)
		check(m.survey()==0 and m.end==1 and not m.writes and m.nv==old.nv)
	m = card(b"grid=9\nrim=89",old.nv)
	check(m.survey()==1 and (-89,0) in m.probes)
	# A replacement file must not reinterpret a saved grid during a print.
	saved = m.read(4)
	reads = attach(m,b"grid=8",fat32=True,fail=FILE32)
	check(m.read(4)==saved and m.z(-7120,0,28)==saved[-89,0] and not reads)
	before = (m.start,len(m.moves),len(m.writes),bytes(m.nv))
	check(m.survey()==0 and reads[-1]==FILE32)
	check((m.start,len(m.moves),len(m.writes),bytes(m.nv))==before)
	for i,nv in enumerate(m.snapshots[:50]):
		t = Machine(IMAGE,nv)
		if i<49:
			check(not t.call("valid") and t.call("ready") and not t.read(4) and not t.z(0,0))
		else:
			check(t.read(4)==m.read(4))
	for prev in [source[0],grid10.IMAGE]:
		t = Machine(prev,m.nv)
		check(not t.call("valid") and t.z(0,0)==0 and not t.read(4))
		check(t.survey()==1)
	for t in [Machine(IMAGE,m.nv),card(None,m.nv)]:
		check(t.survey()==1 and t.probes==m.probes)
	for address,bad in [(q.MODE,b'\2'),(q.D+0x34,pack('f',100)),(q.E+0x320,pack('f',1)),
			(q.E+0x324,pack('f',-1)),(q.E+ORIGIN,b'xx')]:
		t = card(b"grid=5",m.nv)
		t.m.mem_write(address,bad)
		check(not t.survey() and not t.moves and not t.writes)
	for byte in (2,4,25,92,94):
		nv = m.nv.copy()
		nv[ORIGIN+byte] ^= 0x10
		t = Machine(IMAGE,nv)
		check(not t.call("valid") and not t.read(4) and t.z(0,0)==0)
	print("PASS bad configs before motion, absent config, probe failures, interrupted saves and rollback")
