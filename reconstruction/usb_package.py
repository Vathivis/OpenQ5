# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Reproduce the two USB applications and the one-time SD bootstrap offline."""
from argparse import ArgumentParser
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from diagnostic_f103 import ORIGIN, check, digest, inspect
from diagnostic_package import archive
from diagnostic_update import TOOL, TOOL_SHA
from usb_client import APPROVED, BUNDLE, load_bundle, validate
from usb_f103 import INPUTS, OUT, SLOTS, compile_images, images
from usb_test import verify

MONITOR_SHA = "2f65388d29050e029edfe6f3f28c4099738e38dda6c561081ebdfec14a8b73ff"
RAW_SHA = "72304849eb292acd91810ba507e8c13beee3b2b561a11b89581fcd03de465e86"
SD_SHA = "35fa6b5fc14834b30531232d00257598d428467c2659576e2fd68535107d6a5b"
SD = OUT/"OpenQ5-F103-USB1-UNVERIFIED-SD.candidate"


def package_sd(raw):
	check(digest(raw) == RAW_SHA, "Bootstrap differs from reviewed program")
	tool = TOOL.read_bytes()
	check(digest(tool) == TOOL_SHA, "Wrong Klipper release utility")
	with TemporaryDirectory(dir=OUT) as directory:
		work = Path(directory)
		(work/"update_mks_robin.py").write_bytes(tool)
		(work/"bootstrap.raw").write_bytes(raw)
		subprocess.run([sys.executable, "-ISB", "update_mks_robin.py", "bootstrap.raw", "review.candidate"],
			cwd=work, timeout=30, check=True)
		candidate = (work/"review.candidate").read_bytes()
	# Validate only our own occupied application sections and slot A.
	_, _, sections = inspect((OUT/"boot.elf").read_bytes())
	check(len(candidate) == len(raw) and ORIGIN+len(raw) < SLOTS["B"])
	for key in (".vectors", ".text", ".rodata"):
		start = int(sections[key]["start"], 16)-ORIGIN
		end = start+sections[key]["bytes"]
		check(candidate[start:end] == raw[start:end], "Packaged monitor changed", key)
	check(candidate[SLOTS["A"]-ORIGIN:] == raw[SLOTS["A"]-ORIGIN:], "Packaged slot A changed")
	return candidate


def write_output(path, data):
	temp = path.with_suffix(path.suffix+".tmp")
	temp.write_bytes(data)
	check(temp.read_bytes() == data)
	temp.replace(path)
	check(path.read_bytes() == data)


def artifacts():
	return {(name+ext): digest((OUT/(name+ext)).read_bytes())
		for name in ("boot", "A", "B") for ext in (".elf", ".map")}


def main():
	parser = ArgumentParser(description=__doc__, allow_abbrev=False)
	parser.add_argument("--usb-only", action="store_true", help="Build and check later applications without packaging an SD image")
	args = parser.parse_args()
	sources = {path.as_posix(): digest(path.read_bytes()) for path in INPUTS}
	first = compile_images()
	products = artifacts()
	raw, slots = compile_images()
	check(first == (raw, slots) and products == artifacts(), "Different rebuilds")
	monitor, _, _ = inspect((OUT/"boot.elf").read_bytes())
	check(digest(monitor) == MONITOR_SHA, "Requires a different resident updater")
	for name, payload in slots.items():
		validate(name, payload)
	verify()
	check(images()[:2] == first and artifacts() == products, "Images changed during verification")
	check(sources == {path.as_posix(): digest(path.read_bytes()) for path in INPUTS}, "Sources changed")
	result = {"hardware_verified": False, "simulated": "ARM monitor and both diagnostic slots",
		"monitor": MONITOR_SHA, "applications": APPROVED, "artifacts": products, "sources": sources}
	if not args.usb_only:
		sd = package_sd(raw)
		check(sd == package_sd(raw) and digest(sd) == SD_SHA, "Review SD bootstrap")
		write_output(SD, sd)
		result.update(bootstrap_raw=RAW_SHA, bootstrap_sd=SD_SHA, utility=TOOL_SHA)
		print("PASS offline SD candidate", SD, len(sd), digest(sd))
	usb = archive({slot+".slot": data for slot, data in slots.items()})
	write_output(BUNDLE, usb)
	check(load_bundle() == slots, "Wrong archived images")
	result["usb_zip"] = digest(usb)
	review = "review-usb.json" if args.usb_only else "review.json"
	write_output(OUT/review, (json.dumps(result, indent="\t")+"\n").encode())
	print("PASS USB pair", BUNDLE, digest(usb))
	print("No hardware write. The original bootloader is not emulated.")


if __name__ == "__main__":
	main()
