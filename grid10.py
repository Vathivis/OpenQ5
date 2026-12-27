# /// script
# requires-python = ">=3.11"
# dependencies = ["pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Build and check Robin Nano F103 GRID10. Never open a serial port or SD card."""
import argparse
from pathlib import Path
import math
import random
from statistics import median

import unicorn as un
import mesh_test as q
from mesh_test import Machine, ZERO, check, bits, pack, ORIGIN, LAST
from mesh_build import source, build, sha, stock
from optimize import GRID9
from gcode_replay import Interpreter, commands, compare, FIXTURE
from verify import geometry, tower

IMAGE = (*source[0][:3], 'build/F103-grid10')
RAM = 0x20000100
ODD = range(-9, 10, 2)


def target(i, j):
	# Project a square ring onto a circle, rounding each magnitude inward.
	scale = 7600 * max(abs(i), abs(j)) / (9 * math.hypot(i, j))
	return math.trunc(i * scale) / 80, math.trunc(j * scale) / 80


def check_image(raw):
	m = Machine(IMAGE)
	seen = bytearray(len(m.binary))
	for name, offset, size, capacity in m.report['spans']:
		start = int(offset, 16)
		stop = start + size
		check(stop <= len(seen) and 0 < size <= capacity and not any(seen[start:stop]), name)
		seen[start:stop] = bytes([1])*size
	check(len(raw) == 0x73412 and len(raw) < len(seen) <= 0x73800 and not len(seen)%8)
	check(all(seen[len(raw):]) and all(a == b or seen[i] for i,(a,b) in enumerate(zip(raw, m.binary))))
	m.call(0x139c0, until=q.base+0x139c8)
	check(m.messages == ['FIRMWARE_NAME:Robin Q5-2.6-GRID10-F103'])
	m.call(0x53da2, 0x20001974, 0x111a, 201, until=q.base+0x53d2a)
	check(m.m.mem_read(0x20001974, 13) == b'VERSION: 2.6\0' and not m.writes)
	print('PASS image layout, M115 GRID10 and About 2.6')


def write_map(values):
	m = Machine(IMAGE)
	m.m.mem_write(RAM, pack('100h', *values))
	check(m.call('storemap', RAM) == 1)
	return Machine(IMAGE, m.nv)


def check_survey():
	seed = bytearray(ZERO)
	seed[ORIGIN-2:ORIGIN] = b'OK'
	seed[LAST:LAST+6] = b'BEFORE'
	seed[0x546:0x5aa] = pack('25i', *range(-10,15))
	m = Machine(IMAGE, seed)
	check(m.read()[(0,0)] == m.z(0,0) == 2)
	expected = [target(i,j) for j in reversed(ODD) for i in ODD]
	check(len(set(expected)) == 100)
	check(m.survey() == 1 and m.probes == expected and m.start == m.end == 1)
	check(len(m.moves) == 100 and max(math.hypot(*p) for p in m.probes) <= 95)
	check(sum(math.hypot(*p) > 94.98 for p in m.probes) == 36)
	check(len(m.writes) == 52 and m.nv[LAST:] == seed[LAST:] and m.nv[0x3de:ORIGIN] == seed[0x3de:ORIGIN])
	data = {p: m.surface(*p) for p in expected}
	check(m.read(4) == data)
	reload = Machine(IMAGE, m.nv)
	check(reload.read(4) == data)
	for (x,y),z in data.items():
		check(reload.z(round(x*80), round(y*80), 28) == z, x, y)
	print('PASS 100 measured points, 36 near R95, exact G33 coordinates, reload and EEPROM bounds')
	return m


def check_faults(good):
	for n, snap in enumerate(good.snapshots[:50]):
		m = Machine(IMAGE, snap)
		if n < 49:
			check(not m.call('valid') and m.z(0,0) == 0 and not m.read(4), 'interrupted save', n)
			check(m.call('ready') == 1)
		else:
			check(m.read(4) == good.read(4))
	for flag,at in [('queue_error',1),('queue_error',100),('fail',1),('bad',53),('fail',100)]:
		m = Machine(IMAGE, good.nv)
		setattr(m,flag,at)
		check(m.survey() == 0 and not m.writes and m.nv == good.nv and m.end == 1 and len(m.moves) == at)
	for at in (1,2,4,43,48,49,50):
		m = Machine(IMAGE)
		m.drop = at
		check(m.survey() == 0 and not m.call('valid'), 'dropped write', at)
	for index in (1,2,18,92,94):
		nv = good.nv.copy()
		nv[ORIGIN+index] ^= 0x10
		m = Machine(IMAGE, nv)
		check(not m.call('valid') and not m.z(0,0) and not m.read(4), 'bad map', index)
	m = Machine(IMAGE)
	m.nv[ORIGIN+12] = 8
	check(m.survey() == 0 and not m.writes)
	for addr,value in [(q.MODE,b'\2'), (q.D+0x34,pack('f',100)), (q.E+0x320,pack('f',1)),
			(q.E+0x324,pack('f',-1)), (q.E+ORIGIN, b'xx')]:
		m = Machine(IMAGE)
		m.m.mem_write(addr,value)
		check(m.survey() == 0 and not m.moves and not m.writes)
	print('PASS interrupted saves, corrupt records, probe and queue failures, motion prerequisites')


def check_migration(good):
	old = Machine(source[0])
	check(old.survey() == 1)
	new = Machine(IMAGE, old.nv)
	check(old.read() == new.read(4))
	for x in range(-8000, 8001, 727):
		for y in range(-8000, 8001, 913):
			check(old.z(x,y,28) == new.z(x,y,28))
	new.fail = 91
	check(new.survey() == 0 and not new.writes and new.nv == old.nv)
	new = Machine(IMAGE, old.nv)
	check(new.survey() == 1 and new.read(4) == good.read(4))
	back = Machine(source[0], new.nv)
	check(not back.call('valid') and not back.read() and back.z(0,0) == 0)
	check(back.survey() == 1 and back.read() == old.read())
	print('PASS existing GRID9 data, failed and successful upgrades, GRID9 re-calibration after rollback')


def reference(z, x, y):
	# Independent fixed-point inverse and bilinear interpolation.
	radius = min(7600, math.isqrt(x*x+y*y))
	span = round(576*radius/7600)
	extent = max(abs(x),abs(y),1)
	def axis(value):
		n = math.floor(abs(value)*span/extent+0.5)
		return 576 + (-n if value < 0 else n)
	u,v = axis(x),axis(y)
	i,j = min(8,u//128),min(8,v//128)
	f,g = u/128-i,v/128-j
	def row(k):
		return math.floor((1-f)*z[k]+f*z[k+1]+0.5)
	k = j*10+i
	return math.floor((1-g)*row(k)+g*row(k+10)+0.5)


def check_values():
	rng = random.Random(21026)
	for limit in (63, 64, 126, 127, 160):
		values = [limit,-limit] + [rng.randint(-limit,limit) for _ in range(98)]
		m = write_map(values)
		scale = math.ceil(limit/63)
		z = [m.call('sample_at', i) for i in range(100)]
		for orig,actual in zip(values,z):
			check(abs(actual-orig) <= int(scale>1) and actual%scale == 0)
		for j in range(10):
			for i in range(10):
				x,y = target(2*i-9,2*j-9)
				check(m.z(round(x*80),round(y*80)) == z[10*j+i])
		for x,y in [(0,0),(-8000,0),(0,8000),(-7200,-800),(-7600,0)] + [
				(rng.randint(-8000,8000),rng.randint(-8000,8000)) for _ in range(512)]:
			check(m.z(x,y,28) == reference(z,x,y), 'interpolation', x, y)
	for value in (-161,161):
		m = Machine(IMAGE)
		m.m.mem_write(RAM,pack('100h',*([0]*99+[value])))
		check(not m.call('storemap',RAM) and not m.writes)
	m = write_map([12]*100)
	check([m.z(0,0,h) for h in (28,440,800,880)] == [12,6,0,0])
	m.m.mem_write(q.D+0x28,b'\0')
	check(m.z(0,0) == 0)
	m.m.mem_write(q.D+0x28,b'\1')
	m.m.mem_write(q.D+0x10c,b'\x40')
	check(m.z(0,0) == 0)
	print('PASS packing, three scales, 2560 random interpolations, center, rim, fade and disable controls')


def check_left():
	m = Machine(IMAGE)
	m.surface = lambda x,y: -16 if x < -85 and -32 < y < 0 else 0
	check(m.survey() == 1)
	check(m.z(-90*80,-10*80,28) < m.z(-82*80,-10*80,28) < m.z(-70*80,-10*80,28) == 0)
	check(m.z(90*80,-10*80,28) == 0)
	m.call(0x1a720,q.D,bits(-94.4125),bits(-10.4875),bits(.25))
	check(m.read(4)[target(-9,-1)] == 4)
	m.call(0x19678,bits(94.4125),bits(10.4875),bits(-.25))
	check(m.read(4)[target(9,1)] == -20)
	m.call(0x11c5c,q.D,until=q.base+0x11c60)
	check(len(m.read(4)) == 100 and not any(m.read(4).values()))
	print('PASS local depression at the left rim, both adjustment paths and reset')


def check_motion(raw):
	flat = write_map([4]*100)
	initial = bytearray(ZERO)
	initial[0x546:0x5aa] = pack('25i', *([4]*25))
	old = Machine(source[0])
	check(old.survey() == 1)
	lines = list(commands(FIXTURE))
	lines.extend(enumerate(['G1 Z0.35 F1200','G1 X-90 Y-10 F1800','G1 X-84.6 Y-29.5',
		'G1 X-45 Y-1','G1 X-94.4125 Y-10.4875','G1 X0 Y0'],100))
	for single in (False,True):
		for version, nv, test_nv in [('stock',initial,flat.nv), ('grid',old.nv,old.nv)]:
			a = Interpreter(version,raw,nv,single)
			b = Interpreter('grid10',raw,test_nv,single,image=IMAGE)
			for i,cmd in lines:
				compare(a.run(i,cmd), b.run(i,cmd), version+' vs GRID10')
		# A local depression should change the common tower height, never XY.
		low = Machine(IMAGE)
		low.surface = lambda x,y: -16 if x < -85 and -32 < y < 0 else 0
		check(low.survey() == 1)
		a = Interpreter('stock',raw,ZERO,single)
		b = Interpreter('grid10',raw,low.nv,single,image=IMAGE)
		changes = []
		for i,cmd in lines:
			u,v = a.run(i,cmd),b.run(i,cmd)
			check(u['end'] == v['end'] and u['feed_bits'] == v['feed_bits'])
			for s,t in zip(u['segments'],v['segments'],strict=True):
				change = {y-x for x,y in zip(s[1],t[1])}
				check(s[0] == t[0] and len(change)==1 and -16 <= min(change) <= 0)
				changes.extend(change)
		check(min(changes) <= -12, 'missing local Z response')
	print('PASS parser and delta queue in both math modes, flat vs 2.5 and unchanged 9x9 vs 2.6')


def measure():
	# Compare the same 377 positions with the same +0.05 mm surface.
	places = [(x*80,y*80) for x in range(-95,96,5) for y in range(-95,96,5)
		if x*x+y*y <= 95**2][::3]
	nine = Machine(source[0])
	nine.surface = lambda x,y: 4
	check(nine.survey()==1)
	ten = write_map([4]*100)
	for m in (nine,ten):
		count = 0
		def tick(cpu,pc,size,user):
			nonlocal count
			count += 1
		m.m.hook_add(un.UC_HOOK_CODE,tick)
		m.m.ctl_flush_tb()
		for label in ('lookup','faded','double','single','cached'):
			geometry(m,label in ('single','cached'))
			samples = []
			for x,y in places:
				count = 0
				if label in ('lookup','faded'):
					check(m.z(x,y,28 if label=='lookup' else 880)==(4 if label=='lookup' else 0))
				else:
					check(tower(m,x,y,28,label!='cached')[0]==1)
				samples.append(count)
			print(m.label, label, len(samples), 'positions, median ARM instructions', median(samples))


def main(directory, *, export=True):
	q.MODE = 0x2000a44c
	raw = stock(directory,source[0])
	build(directory,source[0])
	check(sha(Path('F103.candidate').read_bytes()) == GRID9, 'GRID9 baseline changed')
	build(directory,source[0],grid10=True)
	check_image(raw)
	m = check_survey()
	check_faults(m)
	check_migration(m)
	check_values()
	check_left()
	check_motion(raw)
	measure()
	if not export:
		return
	out = Path('build/GRID10/Robin_nano.bin')
	out.parent.mkdir(exist_ok=True)
	out.write_bytes(m.binary)
	check(out.read_bytes() == m.binary)
	print(out,len(m.binary),sha(m.binary))


if __name__ == '__main__':
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("directory",type=Path)
	parser.add_argument("--check-only",action="store_true",help="omit the named update file")
	args = parser.parse_args()
	main(args.directory,export=not args.check_only)
