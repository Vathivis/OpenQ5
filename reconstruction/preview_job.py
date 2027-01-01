# /// script
# requires-python = ">=3.15"
# dependencies = ["ziglang==0.14.1"]
# ///
"""Run a local G-code file through a selected OpenQ5 interpreter. No printer connection."""
from argparse import ArgumentParser
from dataclasses import asdict
import json
from pathlib import Path
import subprocess
import sys

from controller_client import grid_profile, result
from usb_client import UpdateError, require

DEFAULT_REVISION = 28
REVISIONS = (13, 14, 26, 27, 28)
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT/"build/openq5-f103/pc"
UNITS = ("executor", "override", "feed", "travel", "path", "arc", "delta", "survey", "homing",
	"temperature", "gcode", "level", "preview", "pulse_queue", "pulse_clock", "program_file",
	"controller", "profile")
SOURCES = [f"firmware/f103/{s}.c" for s in UNITS]+["src/f103/sd_file.c", "src/f103/sd_fat.c",
	"diagnostic/f103/sensors.c", "tools/q5-preview.c"]


def compile_model(revision=DEFAULT_REVISION):
	require(revision in REVISIONS, "Unsupported interpreter revision")
	# The later level controller links the ring and two-contact probe paths.
	extra = ("firmware/f103/rings.c", "firmware/f103/grid_route.c", "firmware/f103/center.c") if revision >= 26 else ()
	# wasm32 uses the same pointer size and file layouts as the Cortex-M3.
	# Keep the firmware's static layout and atomic-access assertions enabled.
	OUT.mkdir(parents=True, exist_ok=True)
	path = OUT/f"q5-preview-dev{revision}.wasm"
	subprocess.run([sys.executable, "-m", "ziglang", "cc", "-target", "wasm32-freestanding",
		"-std=c11", "-O2", "-g0", "-matomics", "-mbulk-memory", "-Wall", "-Wextra", "-Werror",
		"-fno-builtin", "-ffreestanding", "-nostdlib", "-ffunction-sections", "-fdata-sections",
		"-Wl,--no-entry", "-Wl,--export-memory", "-Wl,--gc-sections", f"-DOPENQ5_REVISION={revision}",
		"-DOPENQ5_OVERRIDES", "-DOPENQ5_BUFFERED", "-DOPENQ5_ARCS", "-DOPENQ5_NATIVE",
		"-DOPENQ5_CONTROLLER", "-DOPENQ5_TIMED", *SOURCES, *extra, "-o", path], cwd=ROOT, check=True)
	return path


def report(rows):
	require(len(rows) == 11 and [rows[i] for i in (4, 6, 8, 10)] == ["ok"]*4, "Incomplete C report")
	return dict(asdict(result(rows[:4])), location=rows[5], grid=rows[7], queue=rows[9])


def preview(path, *, profile=None, correct=False, resume=False, binary=None, revision=DEFAULT_REVISION):
	require(path.is_file() and 0 < path.stat().st_size <= 0xffffffff, "Select a nonempty FAT32-size G-code file")
	require(not correct or profile is not None, "--correct needs a survey profile")
	config = b""
	if profile is not None:
		require(profile.is_file(), "Select a Q5.CFG file")
		with profile.open("rb") as src:
			config = src.read(129)
		grid, rim = grid_profile(config)
	if binary is None:
		binary = compile_model(revision)
	with path.open("rb") as job:
		proc = subprocess.run(["node", ROOT/"tools/q5-preview.mjs", binary, config.hex(),
			str(int(correct)), str(int(resume))], stdin=job, stdout=subprocess.PIPE, check=True)
	data = json.loads(proc.stdout)
	if profile is not None:
		scan = report(data["survey"])
		require(scan["state"] == 3 and scan["contacts"] == grid*grid and
			scan["name"] == f"GRID {grid}X{grid} RIM {rim}", "Invalid survey result")
		data["survey"] = scan
	job = report(data.pop("output"))
	require(data.pop("state") == job["state"] and job["state"] in (2, 3, 4), "Invalid preview state")
	if job["state"] == 3:
		require(job["consumed"] == path.stat().st_size and not job["fault"] and not job["detail"],
			"Incomplete file preview")
	# The internal alias identifies a single entry on the virtual volume.
	job["name"] = path.name
	return dict(data, job=job)


def main(argv=None):
	parser = ArgumentParser(description=__doc__, allow_abbrev=False)
	parser.add_argument("file", type=Path)
	parser.add_argument("--revision", type=int, choices=REVISIONS, default=DEFAULT_REVISION,
		help="Select the file interpreter revision (default DEV-%(default)s)")
	parser.add_argument("--profile", type=Path, help="Build a simulated survey from Q5.CFG before the file")
	parser.add_argument("--correct", action="store_true", help="Start with the simulated grid enabled")
	parser.add_argument("--resume-pauses", action="store_true", help="Resume virtual job pauses in this run")
	parser.add_argument("--json", action="store_true", help="Print the model reports as JSON")
	args = parser.parse_args(argv)
	data = preview(args.file, profile=args.profile, correct=args.correct, resume=args.resume_pauses,
		revision=args.revision)
	job = data["job"]
	if args.json:
		print(json.dumps(dict(data, revision=args.revision)))
	else:
		print(f"OpenQ5 DEV-{args.revision} simulation only. No printer connection.")
		if data["survey"]:
			print(f'{data["survey"]["contacts"]} virtual contacts. {job["grid"]}')
		print(job["name"], job["status"], job["location"])
		print(job["commands"], "commands,", job["consumed"], "bytes,", job["ms"], "model ms")
		print("Simulated steps XYZE", *job["steps"])
		print(job["queue"])
		if data["resumed"]:
			print(data["resumed"], "virtual pauses resumed")
		if job["state"] == 2:
			print("Use --resume-pauses to continue through pauses in a new simulation.")
		if job["state"] == 4:
			print("Fault", job["fault"], "detail", job["detail"])
	return {3: 0, 4: 1, 2: 2}[job["state"]]


if __name__ == "__main__":
	try:
		raise SystemExit(main())
	except (OSError, UpdateError, subprocess.CalledProcessError) as error:
		raise SystemExit(f"Preview stopped. {error}")
