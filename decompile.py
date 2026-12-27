# /// script
# requires-python = ">=3.11"
# dependencies = ["pyelftools==0.32", "capstone==5.0.6", "unicorn==2.1.4"]
# ///
"""Generate a local Ghidra project, C listing and index from a verified Q5 archive."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from mesh_build import base, f4base, sha, source, stock
from atlas import analyze
from startup import reconstruct, TARGETS


def seed_order(atlas):
	# A plain Thumb branch can end a routine. If the callee starts with
	# its own PUSH, create it before the caller can absorb its body.
	entries = {row["entry"]:row for row in atlas["functions"]}
	seen = set()

	def visit(row):
		if row["entry"] in seen:
			return
		seen.add(row["entry"])
		for _,target,kind in row["calls"]:
			if kind=="tail_candidate" and target in entries:
				yield from visit(entries[target])
		yield row

	for row in sorted(entries.values(),key=lambda f: (f["name"]!="survey",
			"branch_push" not in f["evidence"], not f["name"], f["entry"])):
		yield from visit(row)


def seeds(atlas):
	for field in atlas["ram"]:
		yield f"ram\t{field['address']}\t{field['name']}\t{field['type']}"
	# A case label need not be a callable function.
	for name, offset in sorted(atlas["commands"].items()):
		yield f"case\t{offset}\t{name}"
	for f in seed_order(atlas):
		name = re.sub(r"[^a-zA-Z0-9_]", "_", f["name"] or "")
		yield f"fn\t{f['entry']}\t{name}"


def export(directory, ghidra, info):
	board = info[3]
	raw = stock(directory, info)
	origin = base if board == "F103" else f4base
	atlas = analyze(raw, board)
	ram, memory = reconstruct(raw, TARGETS[board])
	root = Path("build/ghidra").resolve()
	root.mkdir(parents=True, exist_ok=True)
	# Keep previous analysis and manual project edits. Never pass -overwrite.
	work = Path(tempfile.mkdtemp(prefix=board+"-", dir=root))
	binary = work / (board+".bin")
	binary.write_bytes(raw)
	(work/"static.ram").write_bytes(ram)
	(work/"memory.json").write_text(json.dumps(memory, indent="\t")+"\n", encoding="utf-8")
	symbols = work / "seeds.tsv"
	symbols.write_text("\n".join(seeds(atlas))+"\n", encoding="utf-8")
	launcher = ghidra / "support" / ("analyzeHeadless.bat" if sys.platform == "win32" else "analyzeHeadless")
	command = [launcher, work, board, "-import", binary, "-loader", "BinaryLoader",
		"-loader-baseAddr", hex(origin), "-processor", "ARM:LE:32:Cortex",
		"-scriptPath", Path("ghidra").resolve(), "-preScript", "Q5Seed.java",
		hex(origin), symbols, work/"seeded", work/"static.ram", "-postScript", "Q5Export.java", work]
	print("Analyzing", board, "in", work, flush=True)
	with (work/"headless.log").open("wb") as log:
		subprocess.run(command, check=True, stdout=log, stderr=subprocess.STDOUT)
	# Headless can return success after a script error. Check both scripts.
	if not (work/"seeded").exists() or not (work/"complete").exists():
		raise RuntimeError(f"Missing script output. See {work / 'headless.log'}")
	count = int((work/"seeded").read_text())
	fields = (work/"ram.tsv").read_text(encoding="utf-8").splitlines()
	expected = [f"{f['address']}\t{f['name']}\t{f['type']}" for f in atlas["ram"]]
	if fields!=expected:
		raise RuntimeError(f"Incorrect RAM labels in {work}")
	rows = (work/"functions.tsv").read_text(encoding="utf-8").splitlines()[1:]
	found = {}
	listing = (work/"firmware.c").read_text(encoding="utf-8").splitlines()
	for row in rows:
		offset, address, name, line, status = row.split("\t")
		start = int(offset,16)
		if not 0 <= start < len(raw) or int(address,16) != origin+start or (
				listing[int(line)-1] != f"// {address} {name}"):
			raise ValueError(f"Incorrect function index at {address}")
		found[start] = name
	missing = [f for f in atlas["functions"] if f["entry"] not in found]
	stats = dict(board=board, sha256=sha(raw), seeds=count, indexed=len(rows), ram_labels=len(fields),
		unmatched_labels=[f["name"] for f in atlas["functions"]
			if f["name"] and found.get(f["entry"]) != f["name"]],
		decompiled=sum(row.endswith("\tok") for row in rows), unmatched=missing)
	(work/"summary.json").write_text(json.dumps(stats, indent="\t")+"\n", encoding="utf-8")
	if not count or not stats["decompiled"] or len(found) != len(rows):
		raise RuntimeError(f"Check {work / 'headless.log'}")
	print(board, stats["decompiled"], "of", len(rows), "functions exported,",
		len(missing), "unmatched atlas entries. See", work/"functions.tsv")


if __name__ == "__main__":
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("directory", type=Path)
	parser.add_argument("ghidra", type=Path, help="directory with support/analyzeHeadless")
	parser.add_argument("--board", choices=["F103", "F407"])
	args = parser.parse_args()
	for info in source:
		if not args.board or info[3] == args.board:
			export(args.directory, args.ghidra, info)
