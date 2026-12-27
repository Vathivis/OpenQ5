# /// script
# requires-python = ">=3.11"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Run the Q5 offline checks in order. Never install firmware or access a printer."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from mesh_build import sha, source

ROOT = Path("build/community")
STATUS = ROOT/"preflight.json"
IMAGE = Path("build/F103-community.candidate")
REPORTS = ("preview", "audit", "trace", "leveling", "touch", "settings", "eeprom", "probe", "stop", "stepper")


def digest(path):
	return sha(path.read_bytes())


def load(path):
	return json.loads(path.read_text(encoding="utf-8"))


def inputs(args):
	# A local checkout or a source-only copy must give the same result.
	files = [path for group in ("*.py", "*.h", "*.c", "*.S", "ghidra/*.java", "recovered/*.[ch]", "fixtures/*.gcode")
		for path in sorted(Path(".").glob(group))]
	result = dict(source={p.as_posix():digest(p) for p in files}, config=digest(args.config))
	if args.gcode:
		result.update(gcode=digest(args.gcode), log=digest(args.map))
	return result


def steps(args):
	folder = args.directory
	yield "verify.py", folder
	yield "grid10.py", folder, "--check-only"
	yield "startup_test.py",
	yield "startup.py", folder
	yield "atlas_test.py", folder
	yield "atlas.py", folder
	yield "legacy.py", folder
	yield "community.py", folder, "--config", args.config
	yield "audit.py", folder
	yield "trace_check.py",
	yield "leveling.py", folder
	yield "touch.py", folder
	yield "nv_layout.py", folder
	yield "eeprom.py",
	yield "recovered_test.py", folder
	yield "probe_check.py", folder
	yield "stop_check.py", folder
	yield "stepper.py", folder
	if args.ghidra:
		yield "crosscheck.py", args.ghidra
	if args.gcode:
		yield "path_check.py", args.gcode, args.map
		yield "cadence.py", args.gcode, args.map


def evidence(record):
	"""Check that each result belongs to this image and these inputs."""
	expected = record["inputs"]
	image = digest(IMAGE)
	stock = source[0][1]
	paths = [IMAGE, IMAGE.with_suffix(".elf"), IMAGE.with_suffix(".json"), ROOT/"probes.svg", ROOT/"probes.csv"]
	def report(path, **fields):
		paths.append(path)
		data = load(path)
		for key,value in fields.items():
			if data[key] != value:
				raise ValueError(f"{path} has a different {key}")
		return data
	report(ROOT/"verified.json", output=image, input=stock, size=IMAGE.stat().st_size)
	for name in REPORTS:
		report(ROOT/(name+".json"), image=image)
	if load(ROOT/"preview.json")["config_sha256"] != expected["config"]:
		raise ValueError("The preview uses a different config")
	report(ROOT/"recovered.json", stock=stock)
	for _,original,_,board in source:
		report(Path("build/atlas")/(board+".json"), sha256=original)
		paths.extend(Path("build/startup")/(board+ext) for ext in (".json",".ram"))
	if "crosscheck.py" in record["completed"]:
		report(Path("build/crosscheck/verified.json"), image=image)
	if "gcode" in expected:
		pair = dict(gcode=expected["gcode"], log=expected["log"])
		report(ROOT/"cadence.json", image=image, **pair)
		runs = report(ROOT/"print.json", **pair)["replays"]
		if len(runs)!=2 or any(row["image"]!=image for row in runs):
			raise ValueError("Print replay uses a different image")
	return {p.as_posix():digest(p) for p in paths}


def save(record):
	STATUS.write_text(json.dumps(record,indent="\t")+"\n",encoding="utf-8")


def run(args):
	ROOT.mkdir(exist_ok=True,parents=True)
	record = dict(status="running", hardware_tested=False, completed=[], current="inputs")
	save(record)
	try:
		record["inputs"] = inputs(args)
		archive = args.directory/"Q5.zip"
		if not archive.is_file():
			raise FileNotFoundError(archive)
		env = dict(os.environ,Q5_ARCHIVE=str(archive.resolve()),PYTHONUTF8="1")
		for command in steps(args):
			name = record["current"] = command[0]
			save(record)
			print(f"Running {name}",flush=True)
			start = time.monotonic()
			# Each test has its own global emulator state. Builds share linker files.
			with (ROOT/(name+".log")).open("wb") as stream:
				subprocess.run([sys.executable,"-u",*command],stdout=stream,
					stderr=subprocess.STDOUT,env=env,check=True)
			record["completed"].append(name)
			print(f"PASS {name} ({time.monotonic()-start:.1f} s)",flush=True)
		record["current"] = "evidence"
		if record["inputs"] != inputs(args):
			raise ValueError("Source or input files changed during the tests")
		record["outputs"] = evidence(record)
	except BaseException:
		record["status"] = "failed"
		save(record)
		print("Stopped at",record["current"],"See",ROOT,file=sys.stderr)
		raise
	record.update(status="offline_pass",current=None)
	save(record)
	return record


def check(args):
	record = load(STATUS)
	if record["status"] != "offline_pass":
		raise ValueError("The latest run did not pass")
	# Require all default steps even when a previous run omitted optional checks.
	if (not all(cmd[0] in record["completed"] for cmd in steps(args))
			or inputs(args)!=record["inputs"] or evidence(record)!=record["outputs"]):
		raise ValueError("Tests, source, inputs or outputs do not match the saved run")
	return record


def main():
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("directory",type=Path,nargs="?",help="folder with the matching Q5.zip")
	parser.add_argument("--config",type=Path,default=Path("Q5.CFG"))
	parser.add_argument("--ghidra",type=Path,help="Ghidra installation for the independent emulator")
	parser.add_argument("--gcode",type=Path,help="archived Q5 five-arc test")
	parser.add_argument("--map",type=Path,help="matching GRID10 serial log")
	parser.add_argument("--check",action="store_true",help="verify the last run without rebuilding")
	args = parser.parse_args()
	if not args.directory and not args.check:
		parser.error("Supply the directory with Q5.zip")
	if bool(args.gcode)!=bool(args.map):
		parser.error("Supply --gcode and --map together")
	if Path.cwd()!=Path(__file__).resolve().parent:
		parser.error("Run from the repository root")
	record = check(args) if args.check else run(args)
	print("Verified offline results for",record["outputs"][IMAGE.as_posix()])
	print(len(record["completed"]),"checks.",STATUS)
	print("Hardware tests are still required. No firmware was installed.")


if __name__=="__main__":
	main()
