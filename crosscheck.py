# /// script
# requires-python = ">=3.11"
# dependencies = ["pyelftools==0.32", "unicorn==2.1.4"]
# ///
"""Compare F103 SD access, coordinates, Z correction and guards in Unicorn and Ghidra."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import mesh_test as q
from community_test import RAM, coordinate_bits, reference
from mesh_build import base, sha, source
from patches import NAME
import sd_fixture as sd


def cases():
	for fat32 in (False,True):
		tag = "fat32" if fat32 else "fat16"
		root,sector = (sd.ROOT32,sd.FILE32) if fat32 else (sd.ROOT,sd.FILE)
		start = [0,sd.PARTITION,sd.FSINFO,root] if fat32 else [root]
		good = b"grid=9\nrim=89\n"
		for name,data,fail,expected,reads in (
			("valid",good,None,25,start+[sector]),
			("absent",None,None,10,start),
			("bad",b"grid=11",None,0,start+[sector]),
			("directory",good,root,0,start),
			("data",good,sector,0,start+[sector]),
		):
			yield tag+"-"+name, fat32, data, fail, expected, reads


def math_cases(work,image,planned,tests):
	def add(label,name,args,expected):
		entry = m.report["symbols"][name] if name else base+0x1a534
		result = m.call(name or 0x1a5b0,*args)&0xffffffff
		q.check(result==expected&0xffffffff,label,result,expected)
		planned.append("\t".join(map(str,[label,folder.name,hex(entry),-1,*args])))
		tests[label] = dict(result=result,reads=[])
	def snapshot():
		folder.mkdir()
		(folder/"ram").write_bytes(m.m.mem_read(0x20000000,65536))
	for n in range(5,11):
		for edge in (False,True):
			layout = n+16*edge
			label = f"layout-{layout}"
			folder = work/label
			values = [(i*37+7)%113-56 for i in range(n*n)]
			writer = q.Machine(image)
			writer.m.mem_write(RAM,q.pack(f"{n*n}h",*values))
			q.check(writer.call("storemap",RAM,layout))
			m = q.Machine(image,writer.nv)
			snapshot()
			for i,(x,y) in enumerate(((0,0),(-7167,-33),(-7120,0),(0,7600),(1812,-2345))):
				add(f"{label}-z{i}",None,[q.D,x,y,16],reference(values,x,y,n,edge))
			for i,(x,y) in enumerate(((0,0),(n-2,1),(n//2,0))):
				v = coordinate_bits(x,y,n,edge)
				add(f"{label}-x{i}","coord",[x,y,layout],v)
	for z,active in [(0,0),(1879,0),(1880,0),(1881,0),(16800,1)]:
		m = q.Machine(image)
		m.m.mem_write(q.D+0x94,q.pack("i",z))
		m.m.mem_write(0x2000cda8,bytes([active]))
		folder = work/f"clearance-{z}"
		snapshot()
		add(folder.name,"safe_start",[],int(z>=1880 and not active))
	for feature,height in [(0,18.5),(2,18.5),(1,0),(1,2.05),(1,18.5),(1,211)]:
		m = q.Machine(image)
		m.m.mem_write(q.D+0x94,q.pack("i",1880))
		m.m.mem_write(0x2000a504,bytes([feature]))
		m.m.mem_write(q.E+0x328,q.pack("f",height))
		folder = work/f"sensor-{feature}-{height}"
		snapshot()
		add(folder.name,"safe_start",[],int(feature==1 and height==18.5))


def run(ghidra):
	q.MODE = 0x2000a44c
	image = (*source[0][:3], NAME)
	m = q.Machine(image)
	launcher = ghidra / "support" / ("analyzeHeadless.bat" if sys.platform=="win32" else "analyzeHeadless")
	root = Path("build/crosscheck").resolve()
	root.mkdir(parents=True,exist_ok=True)
	work = Path(tempfile.mkdtemp(prefix="check-",dir=root))
	binary = work/"F103.candidate"
	binary.write_bytes(m.binary)
	entry = m.report["symbols"]["configured"]
	planned,tests = [],{}
	for label,fat32,data,fail,expected,reads in cases():
		folder = work/label
		folder.mkdir()
		descriptor,sectors = sd.volume(data,fat32)
		(folder/"volume").write_bytes(descriptor)
		for index,block in sectors.items():
			(folder/str(index)).write_bytes(block)
		planned.append(f"{label}\t{label}\t{hex(entry)}\t{-1 if fail is None else fail}")
		machine = q.Machine(image)
		actual = sd.attach(machine,data,fail=fail,fat32=fat32)
		q.check(machine.call("configured")==expected and actual==reads,label,actual)
		tests[label] = dict(result=expected,reads=reads)
	# Check the longer FAT32 path on both styles of partition table.
	for partitioned in (False,True):
		label = "chain-"+str(int(partitioned))
		folder = work/label
		folder.mkdir()
		disk,sequence = sd.large_card(b"grid=9\nrim=89",partitioned)
		(folder/"volume").write_bytes(disk[0])
		for index,block in disk[1].items():
			(folder/str(index)).write_bytes(block)
		planned.append(f"{label}\t{label}\t{hex(entry)}\t-1")
		machine = q.Machine(image)
		actual = sd.attach(machine,None,disk=disk)
		reads = ([0,sd.PARTITION,sd.FSINFO] if partitioned else [0,1])+sequence
		q.check(machine.call("configured")==25 and actual==reads)
		tests[label] = dict(result=25,reads=reads)
	files = len(tests)
	math_cases(work,image,planned,tests)
	(work/"cases.tsv").write_text("\n".join(planned)+"\n",encoding="utf-8")
	command = [launcher,work,"Q5Test","-import",binary,"-loader","BinaryLoader",
		"-loader-baseAddr",hex(base),"-processor","ARM:LE:32:Cortex","-noanalysis","-deleteProject",
		"-scriptPath",Path("ghidra").resolve(),"-postScript","Q5Check.java",work]
	log = work/"run.log"
	print("Ghidra log",log,flush=True)
	with log.open("wb") as stream:
		subprocess.run(command,stdout=stream,stderr=subprocess.STDOUT,check=True)
	results = work/"results.tsv"
	if not results.is_file():
		raise RuntimeError(f"No p-code results. See {log}")
	for row in results.read_text(encoding="utf-8").splitlines():
		label,value,steps,requested = row.split("\t")
		test = tests[label]
		requests = list(map(int,requested.split(","))) if requested else []
		q.check(int(value)==test["result"] and requests==test["reads"],row,test)
		q.check("steps" not in test and int(steps)>0)
		test["steps"] = int(steps)
	q.check(all("steps" in test for test in tests.values()))
	report = dict(image=sha(m.binary),entry=hex(entry),cases=tests)
	(root/"verified.json").write_text(json.dumps(report,indent="\t")+"\n",encoding="utf-8")
	print(f"PASS Ghidra and Unicorn agree on {files} file results and {len(tests)-files} arithmetic cases")


if __name__=="__main__":
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("ghidra",type=Path)
	run(parser.parse_args().ghidra)
