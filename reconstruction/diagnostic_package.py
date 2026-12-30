# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Build, emulate and package only the independent offline diagnostic."""
from io import BytesIO
import json
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

import diagnostic_f103 as target
from diagnostic_f103 import OUT, STEM, check, digest
import diagnostic_test

PRODUCTS = tuple(STEM+"."+ext for ext in ("bin", "elf", "map", "json"))
SCREEN = STEM+"-screen.png"
ARCHIVE = STEM+"-OFFLINE.zip"
NOTICE = b"""OPENQ5 F103 DIAG-02 TOOLS  |  UNVERIFIED  |  OFFLINE REVIEW ONLY

DO NOT INSTALL, RENAME FOR INSTALLATION OR COPY TO REMOVABLE MEDIA.
Do not connect to a printer to test this package.

The .bin contains plain ARM application bytes for an assumed Robin Nano V1.2
with STM32F103VE. It contains no bootloader or vendor update wrapper. The
.elf and .map describe the same program. The PNG comes from simulated LCD
writes. OFFLINE-TESTS.json records software checks on this exact binary.
No application image in this package has passed a physical safety check.

The code requests three heater outputs low and five driver enables high,
including the spare connectors in the V1.2_003 and _004 drawings. The pin mapping,
actual voltages through reset and handoff, watchdog state, display, sensor
types, serial link, SD hardware and installed bootloader remain unverified.
On a failed output latch the program requests a floating input. A locked pin
can remain outside software control. Physical voltage depends on board bias.
There is no validated update or recovery procedure for this build.
The program cannot print, move, heat, home, upload or save configuration.
The screen shows requested output states. It cannot measure power.

Review docs/F103-diagnostic.md in the OpenQ5 checkout. Use the emulator only.
"""


def products():
	return {name: (OUT/name).read_bytes() for name in PRODUCTS}


def checksum_list(entries):
	return "".join(f"{digest(data)}  {name}\n" for name, data in sorted(entries.items())).encode("ascii")


def archive(entries):
	stream = BytesIO()
	with ZipFile(stream, "w") as package:
		for name, payload in sorted(entries.items()):
			member = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
			member.create_system = 3
			member.external_attr = 0o100644 << 16
			package.writestr(member, payload, compress_type=ZIP_DEFLATED, compresslevel=9)
	return stream.getvalue()


def validate(blob, expected):
	with ZipFile(BytesIO(blob)) as package:
		check(package.namelist() == sorted(expected), "Wrong package contents")
		check(package.testzip() is None, "Package CRC")
		for name, data in expected.items():
			check(package.read(name) == data, "Wrong packaged file", name)
		raw = package.read(STEM+".bin")
		check(target.inspect(package.read(STEM+".elf"))[0] == raw, "Packaged load mismatch")
		check(json.loads(package.read("OFFLINE-TESTS.json"))["binary_sha256"] == digest(raw),
			"Tests refer to another binary")


def main():
	target.main()
	first = products()
	target.main()
	check(first == products(), "Rebuild differs")
	tests = diagnostic_test.run_tests()
	check(first == products(), "Build changed during tests")
	report = json.loads(first[STEM+".json"])
	check(report["sources"] == {p.as_posix(): digest(p.read_bytes()) for p in target.INPUTS},
		"Source changed during tests")
	evidence = {
		"status": "UNVERIFIED. Emulation only. No hardware evidence or installation approval.",
		"binary_sha256": digest(first[STEM+".bin"]),
		"matching_builds": 2, "model": "Unicorn Cortex-M3 with simulated registers",
		"tests": tests,
	}
	entries = {**first, SCREEN: (OUT/SCREEN).read_bytes(), "OFFLINE-ONLY.txt": NOTICE,
		"OFFLINE-TESTS.json": (json.dumps(evidence, indent="\t")+"\n").encode("utf-8")}
	entries["SHA256SUMS"] = checksum_list(entries)
	blob = archive(entries)
	validate(blob, entries)
	# Save the completed archive only in the ignored local build folder.
	dest = OUT/ARCHIVE
	tmp = dest.with_suffix(".zip.tmp")
	tmp.write_bytes(blob)
	validate(tmp.read_bytes(), entries)
	tmp.replace(dest)
	check(dest.read_bytes() == blob, "Saved package mismatch")
	(OUT/(ARCHIVE+".sha256")).write_bytes(checksum_list({ARCHIVE: blob}))
	print("PASS offline package", dest, len(blob), "bytes", digest(blob))


if __name__ == "__main__":
	main()
