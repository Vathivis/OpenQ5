# /// script
# requires-python = ">=3.11"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Compare visible F103 callers in two identified 2.5 files. Execution checks are opt-in."""
import argparse
from collections import Counter
import csv
from hashlib import sha256
from io import StringIO
from pathlib import Path
import re
from struct import unpack_from
import sys

from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import atlas
from mesh_build import base, source, stock


FIRST = 0x8000
ALTERNATE = "314c2378fa0d2f58d1b3a23b03b08d7e294f37da782aef3e93a8e9d3849a5173"
REPORT = Path("docs/F103-alternate.csv")


def check(ok, *message):
	if not ok:
		raise ValueError(*message)


def reference(path):
	data = path.read_bytes()
	check(len(data) == 472204 and sha256(data).hexdigest() == ALTERNATE, "Unexpected alternate file")
	return bytes(FIRST)+data[FIRST:]


def relocation(original, other, entry):
	# A sequence must occur once in the second file. Find a shared
	# displacement for nearby sequences, then check every mapped block.
	votes = Counter()
	begin = max(FIRST, entry-144)
	for pos in range(begin, begin+289, 4):
		key = original[pos:pos+16]
		found = other.find(key, FIRST)
		if found >= FIRST and not found % 2 and other.find(key, found+1) == -1:
			votes[found-pos] += 1
	choices = votes.most_common(2)
	check(choices and choices[0][1] >= 8 and (len(choices) == 1 or choices[0][1] > 2*choices[1][1]),
		"Ambiguous match", hex(entry), choices)
	return choices[0][0]


def word(data, offset):
	check(FIRST <= offset <= len(data)-4, "Outside the visible application")
	return unpack_from("<I", data, offset)[0]


def literal(data, pc, operand):
	address = re.fullmatch(r"(.+, \[pc, )#(-?0x[0-9a-f]+|-?[0-9]+)\]", operand)
	if address:
		return address[1], word(data, ((pc+4) & ~3)+int(address[2], 0))


def branch(mnemonic, operand):
	if mnemonic.startswith(("b", "cb")) and mnemonic.split(".")[0] not in ("bic", "bics", "bfi", "bfc", "bkpt"):
		match = re.fullmatch(r"(.*)#(0x[0-9a-f]+)", operand)
		if match:
			return match[1], int(match[2], 0)


def instructions(cpu, data, start, end):
	check(FIRST <= start < end <= len(data), "Invalid block bounds")
	call = list(cpu.disasm_lite(data[start:end], start))
	check(sum(i[1] for i in call) == end-start, "Incomplete block", hex(start))
	return call


def compare(cpu, original, other, function, blocks, tables, targets, outside):
	entry = function["entry"]
	shift = relocation(original, other, entry)
	starts = set(function["blocks"])
	counts = Counter()
	for address in sorted(starts):
		block = blocks[address]
		end = block["end"]
		before = instructions(cpu, original, address, end)
		after = instructions(cpu, other, address+shift, end+shift)
		for (p, width, mn, op), (q, size, name, args) in zip(before, after, strict=True):
			check((p+shift, width, mn) == (q, size, name), "Changed instruction", hex(p))
			counts["instructions"] += 1
			if location := branch(mn, op):
				prefix, dest = location
				replacement = branch(name, args)
				check(replacement and replacement[0] == prefix, "Changed branch input", hex(p))
				new = replacement[1]
				if dest in starts:
					check(new == dest+shift, "Changed local destination", hex(p))
					counts["local"] += 1
				elif dest < FIRST:
					check(new == dest, "Changed external service", hex(p))
					outside[p] = q
					counts["outside"] += 1
				else:
					check(FIRST <= new < len(other) and targets.setdefault(dest, new) == new,
						"Inconsistent call destination", hex(p))
					counts["visible"] += 1
			elif mn.startswith("ldr") and (first := literal(original, p, op)):
				second = literal(other, q, args)
				check(second and second[0] == first[0], "Changed literal register", hex(p))
				if first[1] != second[1]:
					check(base+FIRST <= first[1] < base+len(original) and base+FIRST <= second[1] < base+len(other),
						"Changed constant", hex(p))
					counts["flash"] += 1
			elif p == 0x16ac2:
				# The printer setup message moved by eight bytes.
				check((mn, op, args) == ("addw", "r0, pc, #0x44", "r0, pc, #0x4c"), "Unexpected setup reference")
				check(original[0x16b08:0x16b18] == other[0x16b10:0x16b20], "Setup message changed")
			else:
				check(op == args, "Changed operands", hex(p))
		site = block["site"]
		if site in tables:
			kind, cases = tables[site]
			n = len(cases)*{"tbb": 1, "tbh": 2}[kind]
			start = site+4
			check(original[start:start+n] == other[start+shift:start+shift+n], "Changed switch table", hex(site))
			counts["tables"] += 1
	return (function["name"], f"0x{entry:05x}", f"0x{entry+shift:05x}", len(starts),
		*(counts[k] for k in ("instructions", "local", "visible", "outside", "tables", "flash")))


def constructors(original, other, shift):
	# The wrapper, the PC relative table bounds and the BLX loop move
	# together. Only read the four slots. Never fetch the missing body.
	check(original[0x72f90:0x72fc8] == other[0x72f90+shift:0x72fc8+shift], "Constructor loop changed")
	def resolve(image, offset):
		return (word(image, offset)+offset) & 0xfffffffe

	for i in range(4):
		slot = 0x730f0+4*i
		left = resolve(original, slot)
		right = resolve(other, slot+shift)
		if i == 2:
			check(left == right < FIRST, "Third constructor changed")
		else:
			check(left >= FIRST and left+relocation(original, other, left) == right, "Constructor target changed", i)


def render(directory, path, *, thermal=False):
	other = reference(path)
	data = stock(directory, source[0])
	original = bytes(FIRST)+data[FIRST:]
	# Only the 76 vector words and mapped application seed the index.
	index = atlas.analyze(data[:304]+original[304:], "F103")
	cpu = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
	blocks = {b["start"]: b for b in index["blocks"]+index["fragment_blocks"]}
	tables = {pc: (kind, cases) for pc, kind, cases in index["tables"]}
	with Path("docs/F103.csv").open(encoding="utf-8") as file:
		partial = {r["Name"]: int(r["File offset"], 16) for r in csv.DictReader(file) if r["Status"] == "partial"}
	selected = [f for f in index["functions"] if f["name"] in partial]
	check(len(selected) == 20 and {f["name"]: f["entry"] for f in selected} == partial, "Check the partial list")
	targets, outside = {}, {}
	rows = [compare(cpu, original, other, f, blocks, tables, targets, outside) for f in selected+index["fragments"]]
	with Path("docs/F103-services.csv").open(encoding="utf-8") as file:
		sites = {int(r["File offset"], 16) for r in csv.DictReader(file) if r["Kind"] == "direct"}
	exits = {pc for f in index["fragments"] for pc, _ in f["exits"]}
	check(len(sites) == 27 and len(exits) == 7 and sites | exits == outside.keys(), "Check outside references")
	constructors(original, other, relocation(original, other, partial["startup_constructors"]))
	if thermal:
		from thermal_data_layout import verify_layout
		from thermal_reference_boundaries import compare_boundaries
		print("PASS mapped table layout", verify_layout(index, original))
		print("PASS thermal limits per build", compare_boundaries(index, original, other))
	output = StringIO()
	writer = csv.writer(output, lineterminator="\n")
	writer.writerow(("Name", "Baseline offset", "Alternate offset", "Mapped blocks", "Instruction pairs",
		"Local branches", "Other visible branches", "Outside branches", "Switch tables", "Moved flash literals"))
	writer.writerows(rows)
	return output.getvalue()


def main():
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("directory", type=Path, help="Folder containing the original Q5.zip")
	parser.add_argument("alternate", type=Path, help="Separate public alternate F103 file")
	parser.add_argument("--update", action="store_true", help="Write the separate comparison report")
	parser.add_argument("--thermal", action="store_true",
		help="Also run the seven mapped thermal entries to the observed stop or return in each file")
	args = parser.parse_args()
	report = render(args.directory, args.alternate, thermal=args.thermal)
	if args.update:
		REPORT.write_text(report, encoding="utf-8", newline="\n")
	check(REPORT.read_text(encoding="utf-8") == report, "Alternate report has changed")
	print("PASS 20 functions, 3 fragments, 27 calls, 7 fragment exits and 4 constructor slots")


if __name__ == "__main__":
	main()
