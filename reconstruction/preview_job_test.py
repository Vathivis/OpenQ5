# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Compare PC job previews with linked DEV-13, DEV-14 and DEV-26 through DEV-28 ARM images. No physical I/O."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from unicorn import UC_HOOK_CODE, arm_const as arm
from controller_test import AHB, fixture, open_job, reach
from firmware_f103 import images, PREHOME
from firmware_test import touch
from machine import require
from native_program_file_test import example
from native_slicer_test import ABSOLUTE, RELATIVE, END
import preview_job as pc
import reference_test as ref
from reference_test import slot_b
from two_pass_test import TwoPassBoard
from usb_client import LOCKS
from usb_f103 import unpack_slot


def snapshot(b, state):
	rows = reach(b, state, limit=10800)
	for query in ("SIM LINE?", "SIM MAP?", "SIM QUEUE?"):
		rows.extend(b.command(query))
	return pc.report(rows)


def compare(model, folder, raw, slots, names):
	path = folder/"PLATE000.GCO"
	profile = folder/"Q5.CFG"
	profile.write_bytes(b"rim=89\r\ngrid=13\r\n")
	grid_job = (b"G28\nG1 Z20 F3600\nG1 X89\nM25\nM323 S0\nM25\nG1 Z20\nG2 X0 Y-89 I-89\n"
		b"M25\nM323 S1\nG1 Z20\nM25\nG28")
	cases = [
		(example(), "PAUSED", 0), (example(), "COMPLETE", 1),
		(ABSOLUTE+END, "COMPLETE", 0), (RELATIVE+b"M400 U1\n"+END.replace(b"M84\n", b"M18 S180\n"), "COMPLETE", 1),
		(b"G21\r\nG1 X2\n", "POSITION UNKNOWN", 0),
		(b";"+b" "*510+b"\r\nG999", "UNKNOWN COMMAND", 0),
		(b"M107\nG1 X2 X4\n", "BAD LINE", 0), (b"G21\nM112", "STOP COMMAND", 0),
		(b"G28\nM104 S0\nG1 E-1 F320\r\n", "COLD EXTRUSION", 0),
		(b"G92 E0\nG28\n", "POSITION UNKNOWN", 0),
		(b"M323 S1", "NO MODEL GRID", 0), (grid_job, "COMPLETE", 4)
	]
	for i, (job, status, pauses) in enumerate(cases):
		path.write_bytes(job)
		correct = job == grid_job
		data = pc.preview(path, profile=profile if correct else None, correct=correct, resume=bool(pauses), binary=model)
		require(data["job"]["status"] == status and data["resumed"] == pauses, i, data)
		b = (TwoPassBoard(slot_b(raw, slots["B"]), names, 0x9341).boot("B") if i%2 else
			TwoPassBoard(raw, names, 0x8552).boot())
		fixture(b, job)
		if correct:
			b.expect("SIM PROFILE grid=13 rim=89", "SIM ONLY QUEUED", "ok")
			survey = snapshot(b, 3)
			require(data["survey"] == survey, survey, data)
			b.idle()
		else:
			require(data["survey"] is None)
		touch(b, 85, 140)
		touch(b, 77, 66)
		if correct:
			b.expect("SIM MAP ON", "SIM GRID 13X13 RIM 89 NEXT ON FILE NONE", "ok")
		open_job(b)
		for _ in range(pauses):
			reach(b, 2, limit=9000)
			b.expect("SIM RESUME", "ok")
		state = {"PAUSED": 2, "COMPLETE": 3}.get(status, 4)
		expected = snapshot(b, state)
		require(data["job"] == expected, i, expected, data)
		if state == 2:
			b.expect("SIM CANCEL", "ok")
		b.idle()
	print(f"PASS {len(cases)} full PC/ARM reports, both slots and displays, 169 contacts, pauses and errors", flush=True)


def candidate(model, folder, raw, slots, names):
	path = folder/"PLATE000.GCO"
	file = (pc.ROOT/"fixtures/moves.gcode").read_bytes()
	# The repository fixture intentionally starts without a home.
	# Its first travel command must stay blocked after the E reset.
	travel = file.index(b"G1 Z0.20")
	profile = folder/"Q5.CFG"
	profile.write_bytes(b"grid=13\nrim=89\n")
	toggle = b"G28\nG1 Z20 F3600\nG1 X89\nG1 Z0.0999\nM323 S1\nG1 X88.9\n"
	rim = b"G28\nG1 Z100\nG1 X74.2375 Y74.25\n"
	upper = b"M323 S1\nG28\nG1 Z100 F3600\nG1 X-89\nG1 Z196.8375\nG1 Z100\n"
	switch = b"G28\nG1 Z100 F3600\nG1 X-89\nG1 Z196.6875\nM323 S1\nG1 Z100\n"
	cooling = b"G28\nM109 S215\nM109 S200\nG1 X1 E0.1\nM104 S0\nM84\n"
	active = b"G92 E1.25\nG28\nM109 S200\nG1 E1.5 F320\nM104 S0\nM84\n"
	cases = (
		(b"G92 E0\n", "COMPLETE", (0, 0, 0, 0)),
		(file, "POSITION UNKNOWN", (0, 0, 0, 0)),
		(b"G92 E0 Z0\n", "POSITION UNKNOWN", (0, 0, 0, 0)),
		(b"G92 E1.25\nG28\nG1 E1.5 F320\n", "COLD EXTRUSION", (832, 816, 780, 0)),
		(active, "COMPLETE", (832, 816, 780, 92)),
		(b"M83\n"+active, "COMPLETE", (832, 816, 780, 551)),
		(rim+b"G1 X74.25 Y74.2375\n", "COMPLETE", (21692, 11638, 11463, 0)),
		(rim+b"G1 X74.25 Y74.25\n", "MOVE LIMIT", (21691, 11637, 11463, 0)),
		(toggle, "MOVE LIMIT", (24982, 19873, 19914, 0)),
		(toggle.replace(b"0999", b"1000"), "COMPLETE", (24997, 19873, 19919, 0)),
		(switch, "COMPLETE", (27375, 32452, 27400, 0)),
		(upper, "COMPLETE", (27383, 32476, 27424, 0)),
		(upper.replace(b"8375", b"8500"), "MOVE LIMIT", (11889, 16982, 11930, 0)),
		(cooling, "COLD EXTRUSION", (832, 816, 780, 0)),
		(cooling.replace(b"S200", b"R200"), "COMPLETE", (872, 855, 781, 36)),
	)
	identity = "FIRMWARE_NAME:OpenQ5 F103 DEV-14"
	for i, (job, status, steps) in enumerate(cases):
		path.write_bytes(job)
		grid = b"M323" in job
		data = pc.preview(path, profile=profile if grid else None, binary=model)
		result = data["job"]
		require(result["status"] == status and result["steps"] == steps, i, result)
		if job == cooling:
			require(result["location"] == "LINE 4 OFFSET 24 G1" and result["commands"] == 4, result)
		if job == toggle:
			require(result["location"] == "LINE 5 OFFSET 35 M323" and result["grid"].endswith("FILE OFF"), result)
		if job == file:
			require(result["location"] == f"LINE 6 OFFSET {travel} G1" and result["commands"] == 5, result)
		with patch.object(ref, "IDENTITY", identity), patch.object(ref, "REFERENCE", PREHOME):
			b = (ref.ReferenceBoard(slot_b(raw, slots["B"]), names, 0x9341).boot("B") if i%2 else
				ref.ReferenceBoard(raw, names, 0x8552).boot())
		fixture(b, job)
		if grid:
			b.expect("SIM PROFILE grid=13 rim=89", "SIM ONLY QUEUED", "ok")
			require(snapshot(b, 3) == data["survey"] and data["survey"]["contacts"] == 169)
			b.idle()
		touch(b, 85, 140)
		touch(b, 77, 66)
		open_job(b)
		expected = snapshot(b, 3 if status == "COMPLETE" else 4)
		require(result == expected, i, expected, result)
		b.expect("M115", identity, "ok")
		b.expect("G92 E0", "Error:Command disabled")
		b.expect("M114", "Position unknown. Not homed.", "ok")
		b.expect("STATUS", LOCKS, "ok")
		b.idle()
		require(not b.erase and not b.program)
	print(f"PASS {len(cases)} DEV-14 PC/ARM reports, no live E reset, no writes, both slots and displays", flush=True)
	final_pauses(model, folder, raw, slots, names)


def final_pauses(model, folder, raw, slots, names):
	path = folder/"PLATE000.GCO"
	cases = (
		(b"G21\nM0", 1), (b"G21\nM1 ;hold", 1), (b"G21\nM25", 1), (b"G21\nM400 U1", 1),
		(b"M25\r\nM25", 2), (b"G21\nM25\r\n", 1), (b"G21\nM0 ;cancel", None),
		(b"M25 X1", 0), (b"M400 U2", 0)
	)
	for i, (job, resumes) in enumerate(cases):
		path.write_bytes(job)
		paused = pc.preview(path, binary=model)
		first = paused["job"]
		require(not paused["resumed"] and first["status"] == ("BAD PARAMETER" if resumes == 0 else "PAUSED"), first)
		slot = "B" if i%2 else "A"
		_, syms = unpack_slot((PREHOME/(slot+".elf")).read_bytes(), slot)
		record = raw if slot == "A" else slot_b(raw, slots["B"])
		with patch.object(ref, "IDENTITY", "FIRMWARE_NAME:OpenQ5 F103 DEV-14"), patch.object(ref, "REFERENCE", PREHOME):
			b = ref.ReferenceBoard(record, names, 0x8552 if slot == "A" else 0x9341)
			b.boot(slot)
		fixture(b, job)
		touch(b, 85, 140)
		touch(b, 77, 66)
		# Count the actual file and SD session boundaries after directory selection.
		calls = []
		for name in ("q5_job_open", "q5_job_close", "q5_read_end"):
			addr = syms[name] & ~1
			b.u.hook_add(UC_HOOK_CODE, lambda u, pc, size, fn: calls.append(fn), user_data=name, begin=addr, end=addr)
		open_job(b)
		require(snapshot(b, first["state"]) == first, job)
		if resumes != 0:
			require(calls == ["q5_job_open"] and b.get(AHB) & 0x400, calls)
			if resumes is None:
				b.expect("SIM CANCEL", "ok")
				b.summary("CANCELLED")
			else:
				done = pc.preview(path, binary=model, resume=True)
				require(done["resumed"] == resumes and done["job"]["status"] == "COMPLETE", done)
				for n in range(resumes):
					if n:
						reach(b, 2)
						require(calls == ["q5_job_open"] and b.get(AHB) & 0x400, calls)
					b.expect("SIM RESUME", "ok")
				require(snapshot(b, 3) == done["job"] and done["job"]["consumed"] == len(job), job)
		b.expect("SIM RESUME", "Error:Simulation state")
		b.idle()
		b.closed()
		require(calls == ["q5_job_open", "q5_job_close", "q5_read_end"], calls)
		require(not b.erase and not b.program and not b.get(AHB) & 0x400)
	print(f"PASS {len(cases)} DEV-14 PC/ARM final pause cases, one file close on resume, cancel or error", flush=True)


def feed_only_cases(start, revision):
	# Keep DEV-26's lower threshold reproducible. Later builds must refuse
	# a settled temperature below the stock 175 C minimum.
	feed = b"G1 E1 F30\nM400\nM104 S0\nM84\n"
	wait = b"M109 S215\n"
	cold = "COLD EXTRUSION"
	home = (832, 816, 780)
	for slot, setup, status in (
		("B", b"", cold), ("A", b"M104 S215\n", cold), ("B", wait, "COMPLETE"),
		("A", wait+b"M104 S0\n", cold), ("B", wait+b"M112\n", "STOP COMMAND"),
		("A", wait+b"M84\n", "POSITION UNKNOWN"),
	):
		yield slot, start+setup+feed, status, (*home, 367 if status == "COMPLETE" else 0)
	for slot in ("A", "B"):
		for target in (170, 171, 174, 175, 176):
			job = start+f"M109 S{target}\n".encode("ascii")+feed
			# At the first in-band wait, this ramp is still 1 C below
			# target. Check the actual ARM operands below.
			blocked = target <= 175 if revision >= 27 else target == 170
			yield slot, job, cold if blocked else "COMPLETE", (*home, 0 if blocked else 367)
	if revision >= 27:
		# Approach the limit from above. Forward and reverse motion
		# must stop at the first reading below the floor.
		for slot, direction in (("A", 1), ("B", -1)):
			for target in (175, 176):
				length = direction if target == 175 else -direction
				setup = wait+f"M109 R{target}\n".encode("ascii")
				job = start+setup+feed.replace(b"E1 ", f"E{length} ".encode("ascii"))
				if target == 175:
					yield slot, job, "EXTRUSION TEMP LOST", (*home, 201)
				else:
					yield slot, job, "COMPLETE", (*home, 367)


def pla_paths(model, folder, raw, slots, names, *, revision):
	# A virtual card only. Do not send this path or these targets to a printer.
	from firmware_f103 import TARGETS
	from usb_client import RELEASES

	path = folder/"PLATE000.GCO"
	identity = RELEASES[f"dev-{revision}"].identity
	symbols = {slot: unpack_slot((TARGETS[revision][0]/(slot+".elf")).read_bytes(), slot)[1] for slot in slots}
	start = b"G21\nG90\nM83\nG92 E0\nG28\n"
	heat = b"M140 S65\nM104 S215\nM190 S65\nM109 S215\n"
	travel = b"G1 Z30 F1200\nG1 X-10 Y-10 F1200\n"
	end = b"M400\nM104 S0\nM140 S0\nG1 Z30 F1200\nM84\n"
	edges = [f"G1 X{x} Y{y} E0.700 F600\n".encode("ascii") for x, y in ((10, -10), (10, 10), (-10, 10), (-10, -10))]
	square = b"".join(edges)
	heated = start+heat+travel+b"G1 Z0.20 F300\n"
	cases = (
		("B", start+travel+square+end, "COLD EXTRUSION", (16329, 15952, 16215, 0)),
		("A", start+travel+square.replace(b" E0.700", b"")+end, "COMPLETE", (18857, 18480, 18151, 0)),
		("B", heated+square+end, "COMPLETE", (23625, 23248, 22919, 1027)),
		("A", heated+edges[0]+b"M112\n"+b"".join(edges[1:])+end, "STOP COMMAND", (19502, 19125, 18643, 256)),
	)
	# Either sign gives identical step totals. Check the actual direction
	# of every extruder event in the linked DEV-28 preview.
	reversals = {}
	if revision == 28:
		for slot, mode, back in (("A", b"M83", b"-1"), ("B", b"M82", b"0")):
			job = start+b"M109 S215\n"+mode+b"\nG1 E1 F30\nM400\nG1 E"+back+b" F30\nM400\nM104 S0\nM84\n"
			reversals[job] = [1]*367+[-1]*367
			cases += ((slot, job, "COMPLETE", (832, 816, 780, 734)),)
	for slot, job, status, steps in (*cases, *feed_only_cases(start, revision)):
		path.write_bytes(job)
		result = pc.preview(path, binary=model)["job"]
		require(result["status"] == status and result["steps"] == steps, slot, job, result)
		image = slot_b(raw, slots["B"]) if slot == "B" else raw
		with patch.object(ref, "IDENTITY", identity), patch.object(ref, "REFERENCE", TARGETS[revision][0]):
			board = ref.ReferenceBoard(image, names, 0x8552).boot(slot)
		fixture(board, job)
		at_gate = []
		directions = []
		if revision == 28:
			ack = symbols[slot]["q5_clock_ack"] & ~1

			def observe_step(cpu, pc, width, context):
				# Q5PulseClock.step and .positive are the fifth and sixth 32-bit words.
				step = cpu.reg_read(arm.UC_ARM_REG_R2)
				if step & 8:
					clock = cpu.reg_read(arm.UC_ARM_REG_R0)
					require(step == board.get(clock+16))
					directions.append(1 if board.get(clock+20) & 8 else -1)

			board.u.hook_add(UC_HOOK_CODE, observe_step, begin=ack, end=ack)

		if revision >= 27 and any(command in job for command in
				(b"M109 S175\n", b"M109 S176\n", b"M109 R175\n", b"M109 R176\n")):
			address = symbols[slot]["q5_extrusion_ready"] & ~1

			def observe(cpu, pc, width, context):
				heat = cpu.reg_read(arm.UC_ARM_REG_R0)
				target = board.get(heat+24)
				# Earlier home checks have the heater off.
				if target:
					at_gate.append((target, board.get(heat+16)))

			board.u.hook_add(UC_HOOK_CODE, observe, begin=address, end=address)

		touch(board, 85, 140)
		touch(board, 77, 66)
		open_job(board)
		observed = snapshot(board, 3 if status == "COMPLETE" else 4)
		if revision >= 27 and b"M109 S175\n" in job:
			require(at_gate == [(1750, 1740)], at_gate)
		if revision >= 27 and b"M109 S176\n" in job:
			require(at_gate[0] == (1760, 1750) and all(t >= 1750 for _, t in at_gate), at_gate)
		if revision >= 27 and b"M109 R175\n" in job:
			require(at_gate[0] == (1750, 1758) and at_gate[-1] == (1750, 1749)
				and all(t >= 1750 for _, t in at_gate[:-1]), at_gate)
		if revision >= 27 and b"M109 R176\n" in job:
			require(at_gate[0] == (1760, 1768) and min(t for _, t in at_gate) == 1753, at_gate)
		if revision == 28:
			sign = -1 if b"G1 E-1 " in job else 1
			expected = reversals.get(job, [sign]*steps[3])
			require(directions == expected, slot, job, len(directions), sum(directions))
		require(observed == result, slot, observed, result)
		board.expect("STATUS", LOCKS, "ok")
		board.expect("M114", "Position unknown. Not homed.", "ok")
		board.idle()
		require(path.read_bytes() == job and not board.erase and not board.program)
		print(f"PASS DEV-{revision} PC and ARM", slot, status, result["commands"], "commands, steps", steps, flush=True)


def large(model, folder):
	path = folder/"long file.gcode"
	# Cross 128-byte buffers, data sectors and FAT sectors many times.
	block = b"G1 X1 Y1 F1200\nG1 X0 Y0\n"
	data = b"G28\nG1 Z20 F3000\n"+block*10000+b"M84"
	path.write_bytes(data)
	done = pc.preview(path, binary=model)["job"]
	require(done["state"] == 3 and done["commands"] == 20003 and done["consumed"] == len(data), done)
	require(done["name"] == path.name and done["location"] == f"LINE 20003 OFFSET {len(data)-3} M84", done)
	path.write_bytes(data+b"\r\nG999")
	bad = pc.preview(path, binary=model)["job"]
	require(bad["state"] == 4 and bad["status"] == "UNKNOWN COMMAND" and bad["steps"] == done["steps"], bad)
	require(bad["location"] == f"LINE 20004 OFFSET {len(data)+2} G999", bad)
	print(f"PASS {len(data)} bytes, 20003 commands and exact final fault after CRLF", flush=True)


def inputs(model, folder):
	inspection = """const {Module} = WebAssembly;
const m = new Module(require("node:fs").readFileSync(process.argv[1]));
console.log(JSON.stringify(Module.imports(m).map(x => [x.module, x.name, x.kind])));"""
	imports = json.loads(subprocess.check_output(["node", "-e", inspection, model]))
	require(sorted(imports) == [["model", "read", "function"], ["model", "report", "function"]], imports)
	path = folder/"one.gcode"
	profile = folder/"Q5.CFG"
	for job, config, correct in ((b"", None, False), (b"G28", None, True), (b"G28", b"", False),
			(b"G28", b"grid=9\n"*19, True), (b"G28", b"grid=7\nM112\n", False)):
		path.write_bytes(job)
		if config is not None:
			profile.write_bytes(config)
		try:
			pc.preview(path, profile=profile if config is not None else None, correct=correct, binary=model)
		except pc.UpdateError:
			continue
		raise AssertionError((job, config, correct))
	path.write_bytes(b"M25\nM25\nG21")
	profile.write_bytes(b"grid=5")
	pause = pc.preview(path, binary=model, profile=profile)
	require(pause["survey"]["contacts"] == 25 and pause["job"]["state"] == 2 and
		pause["job"]["grid"] == "SIM GRID 5X5 RIM 0 NEXT OFF FILE OFF" and pause["resumed"] == 0, pause)
	done = pc.preview(path, binary=model, resume=True)
	require(done["job"]["state"] == 3 and done["resumed"] == 2, done)
	print("PASS two imports, input validation, optional grid, default stop and explicit resume", flush=True)


def cli(folder):
	# A final pause with no newline distinguishes DEV-13 from later interpreters.
	path = folder/"last line.gcode"
	path.write_bytes(b"M25")
	for args, revision, code in (([], 28, 2), (["--revision", "14"], 14, 2), (["--revision", "13"], 13, 0),
			(["--revision", "26"], 26, 2), (["--revision", "27"], 27, 2),
			(["--revision", "28"], 28, 2), (["--resume-pauses"], 28, 0)):
		run = subprocess.run([sys.executable, "-B", pc.__file__, path, "--json", *args], stdout=subprocess.PIPE)
		require(run.returncode == code, args, run)
		data = json.loads(run.stdout)
		require(data["revision"] == revision and data["job"]["state"] == (2 if code == 2 else 3), data)
		require(data["resumed"] == int("--resume-pauses" in args) and path.read_bytes() == b"M25", data)
	require(pc.preview(path)["job"]["state"] == 2)
	print("PASS DEV-28 default, explicit DEV-13, DEV-14, DEV-26, DEV-27 and DEV-28, pause exit status and resume", flush=True)


def run():
	default = pc.compile_model()
	with TemporaryDirectory(dir=pc.OUT) as work:
		folder = Path(work)
		cli(folder)
		legacy = pc.compile_model(13)
		previous = pc.compile_model(14)
		nozzle = pc.compile_model(26)
		feed = pc.compile_model(27)
		for model in (legacy, previous, nozzle, feed, default):
			inputs(model, folder)
			large(model, folder)
		compare(legacy, folder, *images(True, revision=13))
		candidate(previous, folder, *images(True, revision=14))
		for revision, model in ((26, nozzle), (27, feed), (28, default)):
			pla_paths(model, folder, *images(True, revision=revision), revision=revision)


if __name__ == "__main__":
	run()
