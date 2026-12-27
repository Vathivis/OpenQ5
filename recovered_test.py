# /// script
# requires-python = ">=3.11"
# dependencies = ["pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Check the recovered C modules against original F103 ARM execution."""
import argparse
import ctypes as C
from itertools import product
import json
from pathlib import Path
import platform
import random
import sys

from leveling import Controller, E, OUT, TOWERS, memory
from mesh_build import base, sha, source, stock, zig
from mesh_test import check, pack
from unicorn import UC_HOOK_CODE
from unicorn import arm_const as reg

I = C.c_int32
F = C.c_float
U = C.c_uint16


def compile_model():
	root = Path("build/recovered").resolve()
	root.mkdir(parents=True,exist_ok=True)
	src = "recovered/q5.c"
	options = ("-O2","-ffp-contract=off","-fno-math-errno","-Wall","-Wextra","-Werror")
	if sys.platform=="win32" and platform.machine().lower() in ("amd64","x86_64"):
		output = root/"q5.dll"
		zig("clang","--target=x86_64-pc-windows-msvc",*options,"-ffreestanding","-fno-stack-protector",
			"-msse4.1","-DQ5_NO_CRT","-c",src,"-o",str(root/"q5.o"))
		zig("lld-link","/dll","/noentry","/nodefaultlib","/out:"+str(output),str(root/"q5.o"))
	else:
		output = root/("q5.dll" if sys.platform=="win32" else "q5.so")
		zig("cc",*options,"-shared","-fPIC",src,"-o",str(output))
	lib = C.CDLL(str(output))
	pi,pf = C.POINTER(I),C.POINTER(F)
	lib.q5_settings_sum.argtypes = [C.POINTER(C.c_uint8)]
	lib.q5_endstop_offsets.argtypes = [pf,C.POINTER(U)]
	lib.q5_probe_plane.argtypes = [pf,pf,pf]
	lib.q5_fill_corners.argtypes = [pi]
	lib.q5_fill_corners.restype = None
	lib.q5_correction.argtypes = [pi,I,I,I,I,I,I]
	lib.q5_update_due.argtypes = [pi,I]
	lib.q5_towers.argtypes = [pi,I,I,I,I,I,I,I,pi]
	return lib


def original(raw,single=False):
	c = Controller(None,single)
	c.use_stock(raw)
	return c


def endstops(lib,raw,rng):
	c = original(raw)
	vectors = list(product((0.0,1.0,2.0),repeat=3))
	vectors.extend([tuple(rng.uniform(21.0,25.0) for _ in range(3)) for _ in range(100)])
	ties = 0
	for distances in vectors:
		values = (F*3)(*distances)
		out = (U*3)()
		emit = lib.q5_endstop_offsets(values,out)
		# Distances followed by the two output words and four G333 state flags.
		c.cpu.mem_write(0x2000cd98,pack("3f4x4B",*distances,1,0,1,0))
		expected = [f"M206 T1 P{893+2*i} S{n}" for i,n in enumerate(out)] if emit else []
		check(c.generated()==expected and c.read(0x2000cda8,"4B")== (0,0,0,0),distances)
		ties += int(not emit)
	check(ties==12)
	return dict(cases=len(vectors),tied_minima=ties)


def planes(lib,raw,rng):
	points = [(-80,-48),(80,-48),(0,85)]
	heights = [(0,0,0),(-8,8,0),(0,0,8),(-11,5,12),(15,15,15)]
	heights.extend(tuple(rng.randint(-48,48) for _ in range(3)) for _ in range(35))
	xyz,plane,basis = (F*9)(),(F*3)(),(F*9)()
	check(not lib.q5_probe_plane(xyz,plane,basis))
	for steps in heights:
		c = original(raw)
		c.dispatch("M500")
		bed = dict(zip(points,steps))
		c.plane_height = lambda x,y: bed[x,y]
		found = []
		def solved(cpu,pc,size,user):
			found.append(c.read(cpu.reg_read(reg.UC_ARM_REG_SP)+8,"3f"))
		c.cpu.hook_add(UC_HOOK_CODE,solved,None,base+0x33aa2,base+0x33aa2)
		c.dispatch("G32 S2")
		check(c.contacts==points and len(found)==1)
		for i,((x,y),z) in enumerate(bed.items()):
			xyz[i*3:i*3+3] = [x,y,F((400-z)*F(1/80).value).value+18]
		check(lib.q5_probe_plane(xyz,plane,basis)==1)
		check(list(found[0])==plane[:],"plane",steps,found,plane[:])
		actual = c.read(0x2000cd0c,"9f")
		check(actual==c.read(E+0x34c,"9f") and list(actual)==basis[:],"basis",steps,actual,basis[:])
		memory(c)
	return len(heights)


def mesh(lib,raw,rng):
	c = original(raw)
	c.dispatch("M500")
	cases = 0
	for index in range(6):
		c.homed()
		z = (I*25)(*[rng.randrange(-64,65) for _ in range(25)])
		samples = {(43*(i%5-2),43*(i//5-2)):z[i] for i in range(25)}
		c.m.surface = lambda x,y: samples[x,y]
		c.dispatch("G33")
		check(c.contacts==[(x,y) for y in range(86,-87,-43) for x in range(-86,87,43)
			if abs(x)!=86 or abs(y)!=86])
		lib.q5_fill_corners(z)
		check(list(c.read(E+0x546,"25i"))==z[:],"corner or measurement",index,c.read(E+0x546,"25i"),z[:])
		for h in (0,16,80,81,300,799,800,801):
			for _ in range(50):
				x,y = (rng.randrange(-8000,8001) for _ in range(2))
				expected = lib.q5_correction(z,x,y,h,3440,80,800)
				check(c.m.z(x,y,h)==expected,"correction",x,y,h,expected)
				cases += 1
		memory(c)
		check(c.m.call(0x37db0+0x7c)==lib.q5_settings_sum((C.c_uint8*1100).from_buffer(c.m.nv)))
	return dict(probes=6*21,corners=6*4,corrections=cases)


def moves(lib,raw,rng):
	centers = (I*6)(*TOWERS)
	output = (I*3)()
	count = updates = failures = 0
	for single in (False,True):
		c = original(raw,single)
		z = (I*25)(*[rng.randrange(-30,31) for _ in range(25)])
		c.cpu.mem_write(E+0x546,bytes(z))
		cache = (I*3)()
		c.cpu.mem_write(0x20002878,bytes(cache))
		data = 0x20000100
		for i in range(1100):
			x,y = (rng.randrange(-8000,8001) for _ in range(2))
			h = (16,300,900,-7000)[i//29%4]
			if lib.q5_update_due(cache,h):
				updates += 1
				cache[2] = lib.q5_correction(z,x,y,h,3440,80,800)
			c.cpu.mem_write(data,pack("3i",x,y,h))
			ok = c.m.call(0x1e580+0x7c,data,data+12)
			expected = lib.q5_towers(centers,215*80,x,y,h+cache[2],1200,single,0,output)
			check(c.read(0x20002878,"3i")==tuple(cache),"cache",i)
			check(ok==expected,"reachability",single,i,x,y,h,ok,expected)
			if ok:
				check(c.read(data+12,"3i")==tuple(output),"tower",single,i,c.read(data+12,"3i"),output[:])
			else:
				failures += 1
			count += 1
	check(failures>0 and updates>0)
	return dict(cases=count,refreshes=updates,rejected=failures)


def verify(directory):
	raw = stock(directory,source[0])
	lib = compile_model()
	rng = random.Random(2532)
	report = dict(stock=sha(raw),g333=endstops(lib,raw,rng),g32=planes(lib,raw,rng),
		g33=mesh(lib,raw,rng),delta=moves(lib,raw,rng))
	OUT.mkdir(parents=True,exist_ok=True)
	(OUT/"recovered.json").write_text(json.dumps(report,indent="\t")+"\n",encoding="utf-8")
	print("PASS native C against stock F103",report)


if __name__=="__main__":
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("directory",type=Path)
	verify(parser.parse_args().directory)
