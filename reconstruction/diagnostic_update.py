# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Check the Q5 SD build process on the reviewed DIAG-02 only. No device I/O."""
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from diagnostic_f103 import INPUTS, ORIGIN, OUT, STEM, check, digest, inspect
from diagnostic_package import ARCHIVE, SCREEN, archive, checksum_list
from diagnostic_session import session

# These identify the frozen review, the external build tool and its output.
# Never use this as a converter for an arbitrary file or a vendor application.
REVIEW_SHA = "a1e2add1cf800ad2e263404df28b38b9dd16f3e4a08233432faa5fa6264facde"
RAW_SHA = "de526bf56d9517c10f5095c8e71b9d89091f0417fe99087f17f36b25c9373637"
TOOL_SHA = "3a31d672edc333b79345be753906e88f069b782504a18310632b73d690c57811"
CANDIDATE_SHA = "93fefbc97b5bd0d9b925d4f7fd08e35fc09854babebbc6432c8a7abe7df8a1d9"
TOOL = OUT.parent/"tools/klipper-v0.14.0/update_mks_robin.py"
RESULT = OUT/(STEM+"-SD-REVIEW.zip")
MEMBER = STEM+".candidate"
NOTICE = b"""OPENQ5 DIAG-02 TOOLS | SD FORMAT REVIEW ONLY | DO NOT INSTALL

Keep this archive off removable media. No file in it uses an update name.
This is the result of a host packaging check for the Q5 V1.2 F103.
The installed bootloader, electrical safety and recovery were not tested.
No stock image, bootloader, settings or calibration data are included.
See docs/F103-recovery.md in the OpenQ5 checkout.
"""


def reviewed(blob):
	check(digest(blob) == REVIEW_SHA, "Need the exact DIAG-02 review ZIP")
	with ZipFile(BytesIO(blob)) as package:
		raw, symbols, sections = inspect(package.read(STEM+".elf"))
		check(digest(raw) == RAW_SHA and raw == package.read(STEM+".bin"), "Wrong diagnostic")
		tests = json.loads(package.read("OFFLINE-TESTS.json"))
		check(tests["binary_sha256"] == RAW_SHA, "Wrong test subject")
		report = json.loads(package.read(STEM+".json"))
		check(report["sources"] == {p.as_posix(): digest(p.read_bytes()) for p in INPUTS},
			"Review the changed diagnostic sources first")
		return raw, symbols, sections, package.read(SCREEN)


def prepare(raw, tool):
	check(digest(raw) == RAW_SHA, "Unreviewed program")
	check(digest(tool) == TOOL_SHA, "Need the pinned, unmodified Klipper v0.14.0 build tool")
	# Run the published utility as a separate program in an empty build folder.
	with TemporaryDirectory(dir=OUT) as directory:
		work = Path(directory)
		(work/"update_mks_robin.py").write_bytes(tool)
		(work/"diag.raw").write_bytes(raw)
		subprocess.run([sys.executable, "-ISB", "update_mks_robin.py", "diag.raw", MEMBER],
			cwd=work, check=True, timeout=30)
		return (work/MEMBER).read_bytes()


def verify_payload(candidate, raw, sections):
	check(ORIGIN == 0x08000000 + 28*1024, "Q5 F103 application offset")
	check(len(candidate) == len(raw) == 46012, "Unexpected file size")
	# Only the three populated flash sections of our own application are
	# checked here. No attempt to model the installed loader or its erase policy.
	for name in (".vectors", ".text", ".rodata"):
		section = sections[name]
		start = int(section["start"], 16) - ORIGIN
		stop = start + section["bytes"]
		check(0 <= start < stop <= len(raw) and candidate[start:stop] == raw[start:stop],
			"Application section differs", name)
	check(digest(candidate) == CANDIDATE_SHA, "Unexpected SD candidate")


def bundle(candidate):
	check(digest(candidate) == CANDIDATE_SHA, "Wrong SD candidate")
	entries = {MEMBER: candidate, "DO-NOT-INSTALL.txt": NOTICE}
	entries["SHA256SUMS"] = checksum_list(entries)
	return archive(entries)


def validate(blob):
	with ZipFile(BytesIO(blob)) as package:
		check(package.namelist() == sorted([MEMBER, "DO-NOT-INSTALL.txt", "SHA256SUMS"]),
			"Unexpected name or extra file in SD review")
		candidate = package.read(MEMBER)
		check(blob == bundle(candidate), "SD review contents changed")


def main():
	check(len(sys.argv) == 1, "This offline check takes no paths or device arguments")
	raw, symbols, sections, screen = reviewed((OUT/ARCHIVE).read_bytes())
	check(TOOL.is_file(), "See docs/F103-recovery.md for the pinned external build tool")
	tool = TOOL.read_bytes()
	candidate = prepare(raw, tool)
	check(candidate == prepare(raw, tool), "The two packaging runs differ")
	verify_payload(candidate, raw, sections)
	print("PASS Q5 packaging twice, three linked flash sections,", len(candidate), "bytes", digest(candidate))
	# The emulator starts with the linked program. It does not execute an updater.
	for display in (0x9341, 0x8552):
		session(raw, symbols, display, screen)
	print("PASS original application session on two simulated panels")
	blob = bundle(candidate)
	validate(blob)
	RESULT.write_bytes(blob)
	validate(RESULT.read_bytes())
	print("OFFLINE ONLY", RESULT, len(blob), "bytes", digest(blob))
	print("No loader, device, electrical or recovery test. Do not install.")


if __name__ == "__main__":
	main()
