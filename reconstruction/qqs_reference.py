# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32"]
# ///
"""Compare the visible Q5 2.5 callers with three QQ-S Robin Mini applications."""
import argparse
from collections import defaultdict
import csv
from hashlib import sha256
from io import StringIO
from pathlib import Path
from struct import unpack_from
import sys

from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import atlas


FIRST = 0x8000
BASE = 0x08007000
DOCS = Path("docs")
# Size of the file, SHA-256 from FIRST to EOF, and address of its print job.
# The separate Q5 2.5 file is tied to the baseline by F103-alternate.csv.
REFERENCES = {
	"GitHub-Robin_nano.bin": (472204, "955fea66cf869eda75ad9e83886ea14988445598604cc77b9ac2c69dd7909fbb", 0x200090e0),
	"QQS-2.3-LP.bin": (460998, "6948ab391ea0128a7f244b048e2ecce29173d86cf72a0d212b4fad611032fd67", 0x20008f7c),
	"QQS-2.3-newUI-LP.bin": (471182, "f0dc7a2e7866eb39fea2753375aa89c8ac0e36153987f1f7775eb46d02fae666", 0x20008f90),
	"QQS-2.5.bin": (464046, "bfa01df35928ce116aac529d93afd3204974b98c7fd0d50e15db0f14eb88ce16", 0x200090d0),
}
# Entry offsets in the three comparison files, then the end of each search
# window relative to its entry. Trace from the entry and skip inline data.
# Four lengths are in the same order as REFERENCES.
WINDOWS = {
	"pin_mode": (0x0ee8c, 0x0f2c0, 0x0f024, 0x7e),
	"pin_write": (0x0ef0a, 0x0f33e, 0x0f0a2, 0x20),
	"pin_read": (0x0ef2a, 0x0f35e, 0x0f0c2, 0x1e),
	"main_loop": (0x0fec0, 0x102f4, 0x10058, (0x3da, 0x3da, 0x3e6, 0x3da)),
	"drain_commands": (0x104e8, 0x1091c, 0x10674, (0x22a, 0x236, 0x236, 0x236)),
	"dispatch_m": (0x12614, 0x12a50, 0x127a0, (0x1efc, 0x1e54, 0x1e54, 0x1f3c)),
	"printer_setup": (0x15f48, 0x16384, 0x161a4, 0x67a),
	"dialog_event": (0x25128, 0x25764, 0x25398, (0x368, 0x338, 0x338, 0x368)),
	"receive_commands": (0x26fc8, 0x27604, 0x2735c, (0x1fc2, 0x1fbe, 0x1fbe, 0x1fc2)),
	"fatal_stop": (0x291c8, 0x29804, 0x29560, 0x7c),
	"read_temperature": (0x2f944, 0x3008c, 0x2fd00, 0x3c2),
	"output_mode": (0x379b0, 0x380f8, 0x37d6c, 0x7c),
	"write_output": (0x37a2c, 0x38174, 0x37de8, 0x1e),
	"read_input": (0x37a4a, 0x38192, 0x37e06, 0x1c),
	"config_init": (0x3ea6c, 0x3f406, 0x3ee50, (0x6de, 0x6ca, 0x7b2, 0x6d0)),
	"browser_event": (0x45e24, 0x46c34, 0x4626c, (0xc4c, 0xc40, 0xc4c, 0xc40)),
	"browser_page": (0x46b04, 0x47920, 0x46f4c, (0x6a8, 0x6a2, 0x6a8, 0x6a2)),
	"ui_action": (0x4df88, 0x4f6cc, 0x4e424, (0x1c36, 0x1c26, 0x1c36, 0x1c26)),
	"qr_encode": (0x57914, 0x59c4c, 0x58208, 0xdea),
	"startup_constructors": (0x703a4, 0x72b58, 0x70f70, 0x18),
}


def check(condition, *why):
	if not condition:
		raise ValueError(*why)


def read_application(path):
	length, digest, _ = REFERENCES[path.name]
	with path.open("rb") as stream:
		stream.seek(FIRST)
		application = stream.read()
	check(len(application) == length-FIRST and sha256(application).hexdigest() == digest,
		"Unexpected application", path.name)
	return bytes(FIRST)+application


def word(data, pc):
	check(FIRST <= pc <= len(data)-4, "Invalid data reference", hex(pc))
	return unpack_from("<I", data, pc)[0]


def rows(name):
	with (DOCS/name).open(encoding="utf-8") as file:
		return list(csv.DictReader(file))


def report(columns, results):
	out = StringIO()
	writer = csv.writer(out, lineterminator="\n")
	writer.writerow(columns)
	writer.writerows(results)
	return out.getvalue()


def offset(value):
	return f"0x{value:05x}"


class Caller:
	def __init__(self, cpu, data, entry, span):
		end = entry+span
		check(FIRST <= entry < end <= len(data), "Bad code bounds")
		roots = defaultdict(set, {entry: {"entry"}})
		sizes, flow, tables, _ = atlas.trace(cpu, data[:end], BASE, roots, entry)
		check(set(roots) == {entry} and max(sizes)+sizes[max(sizes)] == end, "Check window", offset(entry))
		functions, blocks = atlas.graph(sizes, flow, roots, {})
		check(len(functions) == 1 and len(blocks) == len(functions[0]["blocks"]), "Disconnected blocks")
		self.entry = entry
		self.blocks = len(blocks)
		self.data = data
		self.sites = []
		self.previous = defaultdict(set)
		self.conditional = set()
		self.ops = {}
		self.literals = {}
		self.shapes = []
		self.tables = [(p-entry, kind, [v-entry for v in cases]) for p, (kind, cases) in sorted(tables.items())]
		predicated = 0
		for pc, width in sorted(sizes.items()):
			instruction, = cpu.disasm(data[pc:pc+width], pc)
			self.ops[pc] = instruction
			op, args = instruction.mnemonic.removesuffix(".w"), instruction.op_str
			if predicated:
				self.conditional.add(pc)
			predicated = len(op)-1 if op.startswith("it") else max(0, predicated-1)
			for kind, dest in flow.get(pc, [("next", pc+width)]):
				check(kind != "indirect" and (kind not in ("next", "case") or dest in sizes),
					"Unresolved edge", offset(pc))
				if kind != "call" and dest in sizes:
					self.previous[dest].add(pc)
				if dest is not None and dest < FIRST:
					check(kind == "call" and op == "bl", "Unexpected service transfer", offset(pc))
					self.sites.append((pc, dest))
			if op == "ldr" and (m := atlas.LITERAL.fullmatch(args)):
				slot = ((pc+4) & ~3)+int(m[2] or "0", 0)
				value = word(data, slot)
				self.literals[pc] = (m[1], value)
				if 0x20000000 <= value < 0x20010000:
					value = "RAM"
				elif BASE+FIRST <= value < BASE+len(data):
					value = "flash"
				args = (m[1], value)
			elif op == "bl" or atlas.BRANCH.fullmatch(op):
				prefix, _, number = args.partition("#")
				target = int(number, 0)
				if target in sizes:
					args = (prefix, "local", target-pc)
				elif target >= FIRST:
					check(target < len(data), "Bad visible target", offset(pc))
					args = (prefix, "visible")
				else:
					args = (prefix, "service", target)
			elif op == "adr" or op in ("addw", "subw") and ", pc," in args:
				args = args.partition("#")[0]
			self.shapes.append((width, instruction.mnemonic, args))

	def job_sources(self, site, job):
		# Follow the first argument backwards across all predecessors.
		# AAPCS preserves r4-r11 across calls. A conditional write may
		# execute or fall through. Reject any other reaching definition.
		work = [(site, "r0")]
		seen, loads = set(), set()
		while work:
			pc, reg = work.pop()
			if (pc, reg) in seen:
				continue
			seen.add((pc, reg))
			check(pc != self.entry and self.previous[pc], "Undefined job", offset(pc), reg)
			for prev in self.previous[pc]:
				ins = self.ops[prev]
				op = ins.mnemonic.removesuffix(".w")
				if op in ("bl", "blx"):
					check(reg in ("r4", "r5", "r6", "r7", "r8", "sb", "sl", "fp"), "Call clobber", offset(prev))
				if reg not in {ins.reg_name(x) for x in ins.regs_access()[1]}:
					work.append((prev, reg))
					continue
				if prev in self.conditional:
					work.append((prev, reg))
				if self.literals.get(prev) == (reg, job):
					loads.add(prev)
				elif op == "mov" and ins.op_str.startswith(reg+", "):
					work.append((prev, ins.op_str.split(", ")[1]))
				else:
					raise ValueError("Unexpected job source", offset(prev), reg, ins.mnemonic, ins.op_str)
		check(loads, "No job literal", offset(site))
		return loads


def constructors(cpu, caller, reference):
	# The two ADDs use PC+4. The table contains signed displacements
	# relative to the individual slot, with the low bit set for Thumb.
	p = caller.entry
	data = caller.data
	check(data[p:p+0x38] == reference.data[reference.entry:reference.entry+0x38], "Changed iterator")
	check(caller.ops[p+0x10].op_str == f"#{hex(p+0x20)}", "Unexpected constructor call")
	start = p+0xc+4+word(data, p+0x1c)+0xc
	end = p+6+4+word(data, p+0x18)+0xe
	check((start, end) == (p+0x160, p+0x170), "Unexpected table bounds")
	targets = []
	for slot in range(start, end, 4):
		address = (slot+word(data, slot)) & 0xffffffff
		check(address & 1, "Missing Thumb bit", offset(slot))
		targets.append(address-1)
	check(targets[2] == 0x130, "Changed third slot")
	# Do not follow slot 3. Check all three visible initializer bodies.
	bodies = [Caller(cpu, data, targets[i], size) for i, size in ((0, 0x6c), (1, 0x28), (3, 0x3c))]
	check([len(c.ops) for c in bodies] == [34, 13, 22] and not any(c.sites for c in bodies),
		"Check the visible initializers")
	timer, motion, serial = [[value for _, value in c.literals.values()] for c in bodies]
	check(timer[1:] == [0x40012c00, 0x40001000] and motion[1] == 0x20001f18 and
		serial[1:] == [0x40013800, 0x40004800], "Initializer data changed")
	return targets, [c.shapes for c in bodies]


def check_setup(callers, builds):
	caller = callers["printer_setup"]
	original = builds[0]["printer_setup"]
	changes = {}
	for pc, left, right in zip(original.ops, original.shapes, caller.shapes, strict=True):
		if left != right:
			changes[pc] = (left, right)
	# Six byte loads and two word loads use shifted settings fields.
	expected = {}
	if caller is not original:
		for pc, field in ((0x164c2, 0x121), (0x164d8, 0x122), (0x164f2, 0x123),
				(0x16564, 0x121), (0x16580, 0x122), (0x1659c, 0x123),
				(0x1679c, 0x158), (0x167ba, 0x158)):
			op = "ldrb.w" if field < 0x158 else "ldr.w"
			expected[pc] = tuple((4, op, f"r0, [r5, #{hex(i)}]") for i in (field, field+4))
	check(changes == expected, "Unexpected setup differences")
	(site, _), = caller.sites
	tail = [i for pc, i in caller.ops.items() if pc > site]
	check(tail[0].mnemonic == "bl", "Expected timer initialization")
	for index, name in enumerate(("pin_mode", "pin_mode", "pin_write", "pin_write")):
		first, second, call = tail[1+3*index:4+3*index]
		check((first.mnemonic, first.op_str) == ("movs", "r1, #1") and
			(second.mnemonic, second.op_str) == ("movs", f"r0, #{hex(47+index%2)}") and
			(call.mnemonic, call.op_str) == ("bl", f"#{hex(callers[name].entry)}"), "Setup continuation")


def check_dispatch(caller):
	# M20 default, M23 lookup and M23 default folder.
	expected = [b"1:\0", b"1:\0", b"1:/\0"]
	refs = []
	for pc, ins in caller.ops.items():
		if caller.sites[0][0]-16 <= pc < caller.sites[-1][0] and ins.mnemonic == "adr":
			address = ((pc+4) & ~3)+int(ins.op_str.partition("#")[2], 0)
			check(FIRST <= address < len(caller.data)-3, "Bad path literal")
			literal = caller.data[address:address+4]
			check(b"\0" in literal, "Unterminated path")
			refs.append(literal[:literal.index(0)+1])
	check(refs == expected, "M20 or M23 path changed")
	# All ten requests stay in the same part of the command dispatch.
	check([pc-caller.entry for pc, _ in caller.sites] ==
		[0x20e, 0x21c, 0x22a, 0x27a, 0x2b2, 0x2f0, 0x314, 0x32c, 0x344, 0x35c],
		"Changed M request order")


def check_stop(caller):
	(site, _), = caller.sites
	pc = caller.entry
	check(site == pc+0x10 and caller.ops[pc+6].op_str == "r0, [r4, #0x78]" and
		caller.ops[pc+10].op_str == "r1, [r0, #0x46c]" and
		caller.ops[pc+14].op_str == f"r1, #{hex(site+4)}", "Changed fatal condition")
	# Test the constant passed to the later stop call separately from the
	# missing file operation. The latter cannot be inferred from this value.
	check(caller.ops[pc+0x5c].op_str == "r0, #1" and caller.ops[pc+0x5e].mnemonic == "bl",
		"Changed stop mode")


def match_site(left, right, a, b):
	# Compare the instructions immediately on each side of the transfer.
	# Nearby local targets can move when a different build inserts code.
	def side(c, pc):
		i = list(c.ops).index(pc)
		check(i >= 2 and pc in c.previous[pc+4], "Missing call context", offset(pc))
		seq = []
		for width, op, args in c.shapes[i-2:i+2]:
			if isinstance(args, tuple) and len(args) == 3 and args[1] == "local":
				args = args[:2]
			seq.append((width, op, args))
		return seq
	check(side(left, a) == side(right, b), "Changed call or continuation", offset(a), offset(b))


def check_tables(key, build, first, caller):
	for (a, kind, before), (b, op, after) in zip(first.tables, caller.tables, strict=True):
		# Both 2.3 versions omit four bytes before the third receiver
		# table. Its 81 destinations move together with the table.
		delta = -4 if key == "receive_commands" and build in (1, 2) and a == 0x16de else 0
		check(kind == op and b == a+delta and after == [t+delta for t in before],
			"Changed switch cases", key, hex(a))
		for p, q in zip(before, after, strict=True):
			check(first.ops[first.entry+p].mnemonic == caller.ops[caller.entry+q].mnemonic,
				"Changed case entry", key, hex(p))


def render(directory):
	cpu = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
	cpu.detail = True
	alternate = {r["Name"]: r for r in rows("F103-alternate.csv")}
	partial = {r["Name"]: r["File offset"] for r in rows("F103.csv") if r["Status"] == "partial"}
	check(partial == {k: alternate[k]["Baseline offset"] for k in WINDOWS}, "Review updated partial list")
	builds, slots = [], []
	for j, (name, (_, _, job)) in enumerate(REFERENCES.items()):
		image = read_application((directory/"QQ-S-comparison-only" if j else directory)/name)
		callers = {}
		builds.append(callers)
		for key, window in WINDOWS.items():
			record = alternate[key]
			entry = window[j-1] if j else int(record["Alternate offset"], 16)
			span = window[-1]
			caller = Caller(cpu, image, entry, span[j] if isinstance(span, tuple) else span)
			callers[key] = caller
			if not j:
				counts = (len(caller.ops), caller.blocks, len(caller.sites), len(caller.tables))
				check(counts == tuple(int(record[k]) for k in
					("Instruction pairs", "Mapped blocks", "Outside branches", "Switch tables")), key, counts)
			first = builds[0][key]
			check_tables(key, j, first, caller)
			for (a, t), (b, u) in zip(first.sites, caller.sites, strict=True):
				check(t == u, "Changed call destination", key)
				match_site(first, caller, a, b)
				caller.job_sources(b, job)
		check_setup(callers, builds)
		check_dispatch(callers["dispatch_m"])
		check_stop(callers["fatal_stop"])
		targets, bodies = constructors(cpu, callers["startup_constructors"], builds[0]["startup_constructors"])
		if not j:
			known = bodies
		check(bodies == known, "Changed initializer instructions")
		slots.append(targets)

	files = ("Q5 alternate", "QQ-S 2.3 LP", "QQ-S 2.3 new UI LP", "QQ-S 2.5")
	functions = []
	calls = {}
	for name, original in builds[0].items():
		group = [b[name] for b in builds]
		baseline = int(partial[name], 16)
		functions.append((name, offset(baseline), *(offset(c.entry) for c in group),
			*(len(c.ops) for c in group), *(c.blocks for c in group),
			*("same" if c.shapes == original.shapes else "different" for c in group[1:])))
		for i, (pc, target) in enumerate(original.sites):
			site = offset(pc-original.entry+baseline)
			check(site not in calls, "Duplicate site", site)
			calls[site] = name, [c.sites[i][0] for c in group], target
	check(len(calls) == 27 and len({target for _, _, target in calls.values()}) == 16, "Service groups")
	# The indirect call is in the iterator at wrapper + 0x20.
	runner = "startup_constructors"
	calls[offset(int(partial[runner], 16)+0x2e)] = (
		"run_constructors", [b[runner].entry+0x2e for b in builds], slots[0][2])
	services = []
	for row in rows("F103-services.csv"):
		site = row["File offset"]
		caller, pcs, target = calls.pop(site)
		check(row["Caller"] == caller, "Service owner changed", site)
		services.append((caller, row["Request"] or row["Target group"], row["Kind"], site,
			*map(offset, pcs), offset(target)))
	check(not calls, "Unexpected service", calls)
	return {
		"F103-qqs.csv": report(("Name", "Q5 entry", *(f+" entry" for f in files),
			*(f+" instructions" for f in files), *(f+" blocks" for f in files),
			*(f+" normalized instructions" for f in files[1:])), functions),
		"F103-qqs-services.csv": report(("Caller", "Request", "Kind", "Q5 site",
			*(f+" site" for f in files), "Common target"), services),
	}


def main():
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("directory", type=Path, help="Folder with GitHub-Robin_nano.bin and QQ-S-comparison-only/")
	parser.add_argument("--update", action="store_true", help="Write the two separate comparison reports")
	args = parser.parse_args()
	for name, contents in render(args.directory).items():
		path = DOCS/name
		if args.update:
			path.write_text(contents, encoding="utf-8", newline="\n")
		check(path.read_text(encoding="utf-8") == contents, "Review changed report", path)
	print("PASS 20 entries, 27 job arguments and four constructor slots per application")
	print("PASS 16 direct targets and the third initializer remain outside the available code")


if __name__ == "__main__":
	main()
