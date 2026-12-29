# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Compile and test OpenQ5 operations without application startup or a reply dispatcher."""
from argparse import ArgumentParser
from pathlib import Path
import sys

sys.path.insert(1, str(Path(__file__).resolve().parents[1]))

import build
from machine import require
from service_coverage import OPERATIONS

# Only these translation units are needed. Do not link the full application,
# default boundary, vectors, firmware adapters or generated test doubles.
CORE = """
display_print double format_output gpio interrupts limits numbers numeric_arithmetic
numeric_convert numeric_decimal numeric_digits numeric_integer numeric_locale numeric_scale
nv report runtime sd_allocate sd_browser_page sd_card sd_config_tail sd_directory sd_disk
sd_fat sd_file sd_init sd_list sd_name sd_open sd_power sd_read sd_remove sd_spi_setup
sd_stream sd_write serial settings spi transfer_buffer transfer_helpers
""".split()
SERVICES = ("card_browser", "card_job", "card_record", "settings_fields", "settings_reader", "simulated_stop")
GROUPS = {
	"card": ("Mount", "Release", "Read configuration", "Remove file"),
	"record": ("Poll print controls", "Start recording", "Record command", "End recording"),
	"browser": ("List files", "Scan directory", "Select", "Start by name"),
	"control": ("Start", "Pause", "Report progress", "Fatal stop"),
}
FORBIDDEN = {"openq5_resume", "openq5_entry", "openq5_vectors", "openq5_card_command",
	"q5_main", "q5_main_loop", "q5_dispatch_m", "q5_receive_commands", "q5_drain_commands"}


def compile_objects(folder):
	folder.mkdir(parents=True, exist_ok=True)
	objects = []
	for base, sources in ((build.SRC, CORE), (build.SERVICES, SERVICES)):
		for name in sources:
			obj = folder/(name+".o")
			build.zig("clang", *build.FLAGS, "-ffunction-sections", "-fdata-sections", "-I", build.SRC,
				"-I", build.SERVICES, "-c", base/(name+".c"), "-o", obj)
			objects.append(obj)
	return objects, build.compile_runtime(folder)


def link(folder, objects, runtime, name, operations):
	roots = [OPERATIONS[op] for op in operations]
	# Record tests route the actual card interrupt. It is an additional
	# hardware entry, outside the count of replacement operations.
	if name in ("record", "combined"):
		roots.append("q5_sdio_irq")
	out = folder/(name+".elf")
	build.zig("ld.lld", "--fatal-warnings", "--entry=0", f"-Ttext={build.CODE:#x}", "--gc-sections",
		*("-u"+root for root in roots), "-uq5_copy_bytes", *objects, runtime,
		"--defsym=__aeabi_memcpy=q5_copy_bytes", "-o", out)
	elf, sections, symbols = build.read_link(out)
	require(elf["e_machine"] == "EM_ARM" and elf["e_entry"] == 0)
	require(not (symbols.keys() & FORBIDDEN), name, symbols.keys() & FORBIDDEN)
	require(symbols["__aeabi_memcpy"] == symbols["q5_copy_bytes"])
	require(len({symbols[root] for root in roots}) == len(roots))
	for root in roots:
		address = symbols[root]
		require(address & 1 and any(base <= address-1 < base+len(blob) for base, blob in sections.items()), root)
	return sections, symbols


def checks():
	import component_card_test
	import display_direct_services
	import job_operations_test
	import sd_group_test

	return {
		"card": component_card_test.verify,
		"record": sd_group_test.verify,
		"browser": display_direct_services.verify,
		"control": job_operations_test.verify,
	}


def run(build_only=False):
	require(sorted(sum(GROUPS.values(), ())) == sorted(OPERATIONS) and len(OPERATIONS) == 16)
	folder = build.OUT/"components"
	objects, runtime = compile_objects(folder)
	for op, root in OPERATIONS.items():
		link(folder, objects, runtime, root, (op,))
	print("PASS", len(objects), "source files,", len(OPERATIONS), "individual ARM links", flush=True)
	tests = {} if build_only else checks()
	for name, group in (*GROUPS.items(), ("combined", OPERATIONS)):
		sections, symbols = link(folder, objects, runtime, name, group)
		print("PASS", name, len(group), "roots,", sum(n.startswith("q5_") for n in symbols),
			"Q5 functions,", sum(map(len, sections.values())), "bytes", flush=True)
		for suite, verify in tests.items():
			if name in (suite, "combined"):
				print("PASS", name, suite, verify(sections, symbols), flush=True)


if __name__ == "__main__":
	parser = ArgumentParser(description=__doc__)
	parser.add_argument("--build-only", action="store_true", help="Link each operation, each group and the full set")
	run(parser.parse_args().build_only)
