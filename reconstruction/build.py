"""Build the reconstructed sources without an original image or vendor library."""
from io import BytesIO
from pathlib import Path
import re
import subprocess
import sys

from elftools.elf.elffile import ELFFile
import ziglang

OUT = Path("build/reconstruction")
SRC = Path("src/f103")
SERVICES = Path("src/services")
SERVICE_MAIN = SERVICES/"application_services.c"
# Test-only memory. Neither region is an installation address on the board.
CODE = 0x08100000
IMPORTS = 0x08180000
FRAGMENTS = ("openq5_config_address_tail", "openq5_config_line_tail", "openq5_config_finish_file")
CONFIG_IO = ("openq5_config_line_to", "openq5_config_save")
FLAGS = (
	"--target=thumbv7m-none-eabi", "-mcpu=cortex-m3", "-mthumb", "-mfloat-abi=soft",
	"-isystem", Path(ziglang.__file__).parent/"lib/include",
	"-std=c11", "-Oz", "-ffreestanding", "-fno-builtin", "-ffp-contract=off",
	"-munaligned-access", "-fno-stack-protector", "-fno-unwind-tables",
	"-fno-asynchronous-unwind-tables", "-Wall", "-Wextra", "-Werror", "-Wmissing-prototypes"
)


def zig(*args):
	subprocess.run([sys.executable, "-m", "ziglang", *args], check=True)


def symbols(elf):
	return {s.name: s["st_value"] for s in elf.get_section_by_name(".symtab").iter_symbols()
		if s["st_info"]["bind"] == "STB_GLOBAL" and s["st_shndx"] != "SHN_UNDEF"}


def compile_sources():
	OUT.mkdir(parents=True, exist_ok=True)
	objects, owners = [], {}
	for src in sorted(SRC.glob("*.c")):
		obj = OUT/(src.stem + ".o")
		zig("clang", *FLAGS, "-c", src, "-o", obj)
		for name in symbols(ELFFile(BytesIO(obj.read_bytes()))):
			# The ABI helper belongs in the archive, outside the stock function list.
			if src.name == "aeabi.c" and name == "__aeabi_fcmpgt":
				continue
			# Test adapters do not contribute to the stock function list.
			if src.name == "vectors.c" and name in ("openq5_entry", "openq5_vectors"):
				continue
			if src.name == "boundaries.c" and name == "openq5_resume":
				continue
			if src.name == "sd_config_tail.c" and name in (*FRAGMENTS, *CONFIG_IO):
				continue
			if name in owners:
				raise ValueError(f"Duplicate definition of {name}")
			owners[name] = src
		objects.append(obj)
	if not owners:
		raise ValueError("No ARM source files")
	# Only an explicit provider refers to these replacement modules. The
	# normal comparison link must not pull them in or count them as stock.
	for src in sorted(SERVICES.glob("*.c")):
		if src == SERVICE_MAIN:
			continue
		obj = OUT/("service_" + src.stem + ".o")
		zig("clang", *FLAGS, "-ffunction-sections", "-I", SRC, "-c", src, "-o", obj)
		names = symbols(ELFFile(BytesIO(obj.read_bytes())))
		if any(not name.startswith("openq5_") or name == "openq5_resume" for name in names):
			raise ValueError(f"Unexpected service export in {src}")
		objects.append(obj)
	# Build a fresh archive so removed sources cannot survive in it.
	archive = OUT/"libopenq5.a"
	temp = OUT/"new.a"
	temp.unlink(missing_ok=True)
	zig("ar", "rcsD", temp, *objects)
	temp.replace(archive)
	return archive, owners


def compile_runtime(folder):
	# The Cortex-M3 has no hardware floating point. Use the compiler's
	# ordinary runtime for arithmetic, never a call into the stock file.
	runtime = folder/"builtins.a"
	zig("build-lib", Path(ziglang.__file__).parent/"lib/compiler_rt.zig",
		"-target", "thumb-freestanding-eabi", "-mcpu", "cortex_m3", "-O", "ReleaseSmall",
		"-ffunction-sections", "-fno-compiler-rt", "-femit-bin=" + str(runtime))
	return runtime


def read_link(out):
	elf = ELFFile(BytesIO(out.read_bytes()))
	undefined = [s.name for s in elf.get_section_by_name(".symtab").iter_symbols()
		if s.name and s["st_shndx"] == "SHN_UNDEF"]
	if undefined:
		raise ValueError(f"Unresolved ARM symbols: {undefined}")
	sections = {}
	for section in elf.iter_sections():
		if section["sh_flags"] & 2 and section.data_size:
			start = section["sh_addr"]
			if not CODE <= start < start + section.data_size <= IMPORTS or section["sh_flags"] & 1:
				raise ValueError(f"Unexpected test section {section.name} at {start:#x}")
			sections[start] = section.data()
	return elf, sections, symbols(elf)


def link_test(archive, owners, *, application=False, provider=None, panel_guards=True,
		staged_settings=True, display_fields=True, confirm_recovery=False, reject_uploads=True,
		check_recovery=False, check_sensors=False, panel_identifier=False, hold_recovery=False,
		protect_recovery_media=False, reject_diagnostics=False, cold_start=False, panel_temperatures=False,
		inspect_job=False, stop_guard=False, guard_selection=False, check_samples=False,
		inspection_panel=False, simulated_board=False, simulated_panel=False):
	if simulated_panel and not simulated_board:
		raise ValueError("The simulated print panel requires the independent simulator")
	if simulated_board and not (stop_guard and check_samples and guard_selection):
		raise ValueError("The simulated board needs stop, sample and file selection checks")
	if inspection_panel and not (inspect_job and guard_selection):
		raise ValueError("The inspection panel requires read-only file inspection and guarded selection")
	if check_samples and not stop_guard:
		raise ValueError("Temperature acquisition checks require the simulated stop policy")
	if guard_selection and not (protect_recovery_media and (panel_temperatures or inspect_job)):
		raise ValueError("File confirmation needs a protected service link or read-only inspection")
	if stop_guard and (cold_start or not (protect_recovery_media and reject_diagnostics
			and panel_temperatures and panel_identifier and display_fields)):
		raise ValueError("The stop experiment requires the protected service link and cannot modify a cold link")
	if inspect_job and not cold_start:
		raise ValueError("File inspection requires the cold build with heat and motion inhibited")
	if panel_temperatures and provider != SERVICE_MAIN:
		raise ValueError("Panel rounding is an application replacement")
	if cold_start and not (protect_recovery_media and reject_diagnostics and panel_identifier and display_fields):
		raise ValueError("The cold emulator build requires the complete application guards")
	if reject_diagnostics and not check_sensors:
		raise ValueError("Check active sensors before rejecting automatic diagnostics")
	if protect_recovery_media and not (hold_recovery and panel_guards and reject_uploads):
		raise ValueError("Recovery media checks require a held prompt and upload and panel guards")
	if hold_recovery and not check_recovery:
		raise ValueError("A pending recovery decision requires checked recovery")
	if panel_identifier and provider != SERVICE_MAIN:
		raise ValueError("The isolated identifier is an application service replacement")
	if check_recovery and (provider != SERVICE_MAIN or not confirm_recovery):
		raise ValueError("Checked recovery requires the application service confirmation link")
	if check_sensors and (provider != SERVICE_MAIN or not staged_settings):
		raise ValueError("Sensor checks require the staged application settings reader")
	# A missing implementation must have an explicit service declaration.
	headers = [SRC/"services.h", *sorted(SRC.glob("command_io.h")), *sorted(SRC.glob("numeric_input.h")),
		*sorted(SRC.glob("sd_*_io.h")),
		*sorted(SRC.glob("display_*_io.h")), *sorted(SRC.glob("thermal_*_io.h"))]
	declared = dict.fromkeys(name for header in headers
		for name in re.findall(r"\b(q5_\w+)\(", header.read_text(encoding="utf-8")))
	imports = {name: IMPORTS + i*4 for i, name in enumerate(declared) if name not in owners}
	runtime = compile_runtime(OUT)
	out = OUT/"compare.elf"
	extra = []
	if provider is not None:
		if not application:
			raise ValueError("A service provider requires an application link")
		obj = OUT/(provider.stem+".o")
		flags = []
		if provider == SERVICE_MAIN:
			if check_sensors:
				flags.append("-DOPENQ5_CHECK_SENSORS")
			if cold_start:
				flags.append("-DOPENQ5_COLD_START")
			if simulated_board:
				flags.append("-DOPENQ5_SIMULATED_BOARD")
			if stop_guard:
				flags.append("-DOPENQ5_STOP_GUARD")
			if reject_diagnostics:
				flags.append("-DOPENQ5_REJECT_DIAGNOSTICS")
			if reject_uploads:
				flags.append("-DOPENQ5_REJECT_UPLOADS")
			if not staged_settings:
				flags.append("-DOPENQ5_IMMEDIATE_SETTINGS")
			if not display_fields:
				flags.append("-DOPENQ5_SCALAR_SETTINGS")
		zig("clang", *FLAGS, *flags, "-I", SRC, "-I", SERVICES, "-c", provider, "-o", obj)
		if set(symbols(ELFFile(BytesIO(obj.read_bytes())))) != {"openq5_resume"}:
			raise ValueError("The provider must export only openq5_resume")
		extra.append(obj)
		out = OUT/(provider.stem+".elf")
		# Only the application service link gets the earlier selection
		# checks. The unchanged archive supplies every comparison build.
		if provider == SERVICE_MAIN:
			guards = {}
			for enabled, policy, sources in (
				(panel_guards, "OPENQ5_PANEL_GUARDS", ("sd_browser_event", "display_actions")),
				(confirm_recovery, "OPENQ5_CONFIRM_RECOVERY", ("sd_reopen",)),
				(reject_uploads, "OPENQ5_REJECT_UPLOADS", ("sd_main_loop", "sd_drain")),
				(check_recovery, "OPENQ5_CHECK_RECOVERY", ("display_actions", "sd_position", "sd_scan")),
				(panel_identifier, "OPENQ5_PANEL_IDENTIFIER", ("display_link",)),
				(panel_temperatures or cold_start, "OPENQ5_PANEL_TEMPERATURES",
					("display_home", "display_refresh", "display_print", "display_dispatch")),
				(hold_recovery, "OPENQ5_HOLD_RECOVERY", ("dispatch_m",)),
				(protect_recovery_media, "OPENQ5_PROTECT_RECOVERY_MEDIA",
					("dispatch_m", "display_actions", "sd_main_loop", "card_job")),
				(guard_selection, "OPENQ5_GUARD_SELECTION",
					("command_input", "dispatch_m", "display_actions", "sd_browser_event", "card_job")),
				(check_samples, "OPENQ5_CHECK_SAMPLES", ("settings_reader", "settings_fields",
					"thermal_sensor", "thermal_pwm", "thermal_control", "thermal_tune")),
				(cold_start, "OPENQ5_COLD_START", ("platform", "application", "printer_setup",
					"display_fixed", "display_choices", "display_assets", "display_home",
					"dispatch", "timers", "thermal_pwm", "settings_reader", "sd_main_loop")),
				(simulated_board, "OPENQ5_SIMULATED_BOARD", ("platform", "application", "printer_setup",
					"display_fixed", "display_choices", "display_assets", "display_home",
					"settings_reader", "sd_main_loop", "sd_disk", "command_input", "dispatch_m", "simulated_stop")),
				(inspect_job, "OPENQ5_INSPECT_JOB", ("card_job", "command_input", "dispatch",
					"dispatch_m", "sd_main_loop")),
				(inspection_panel, "OPENQ5_INSPECTION_PANEL", ("display_fixed", "display_home",
					"card_job", "sd_main_loop", "dispatch_m")),
				(inspection_panel or simulated_panel, "OPENQ5_FILE_PANEL", ("application", "display_assets",
					"display_choices", "display_fixed", "display_home", "display_dialog",
					"display_print_page", "display_print", "display_refresh", "display_touch",
					"display_pointer", "display_actions", "card_job",
					"dispatch_m", "sd_browser_event", "sd_browser_page",
					"card_browser", "sd_list", "sd_name")),
				(simulated_panel, "OPENQ5_SIMULATED_PANEL", ("application", "display_home", "display_actions", "card_job",
					"display_print_page", "display_refresh", "command_input", "dispatch_m", "card_browser",
					"simulated_stop", "inspection_panel")),
				(stop_guard, "OPENQ5_STOP_GUARD", ("serial", "timers", "thermal_pwm",
					"thermal_control", "thermal_targets", "thermal_tune", "thermal_periodic", "dispatch",
					"dispatch_g", "dispatch_m", "stop", "card_job", "sd_main_loop", "settings_reader")),
			):
				if enabled:
					for name in sources:
						guards.setdefault(name, []).append("-D"+policy)
			for name, policies in guards.items():
				guard = OUT/("guarded_" + name + ".o")
				folder = SERVICES if name in ("card_job", "card_browser", "settings_reader",
					"settings_fields", "simulated_stop", "inspection_panel") else SRC
				zig("clang", *FLAGS, *policies, "-I", SRC, "-I", SERVICES, "-c", folder/(name+".c"), "-o", guard)
				extra.append(guard)
	# The bundled compiler runtime can lower its memcpy back to itself.
	copy = ["--defsym=__aeabi_memcpy=q5_copy_bytes"] if "q5_copy_bytes" in owners else []
	entry = ["--entry=openq5_entry", "-uopenq5_vectors"] if application else ["--entry=0"]
	# Preserve the three independently checked parser fragments even without
	# an original entry point. They are separate from the function count.
	fragments = FRAGMENTS if application and "q5_config_init" in owners else ()
	zig("ld.lld", "--fatal-warnings", *entry, f"-Ttext={CODE:#x}", "--gc-sections",
		*("-u" + k for k in (*sorted(owners), *fragments)), *extra, archive, runtime, *copy,
		*(f"--defsym={k}={v+1:#x}" for k, v in imports.items()), "-o", out)
	elf, sections, names = read_link(out)
	if provider is None:
		adapters = {"openq5_entry", "openq5_vectors", "openq5_resume", *FRAGMENTS, *CONFIG_IO}
		if any(k.startswith("openq5_") and k not in adapters for k in names):
			raise ValueError("Unexpected replacement in the comparison link")
	if not set(fragments) <= names.keys():
		raise ValueError("Missing SD settings fragment")
	if application and (elf["e_entry"] != names["openq5_entry"] or not elf["e_entry"] & 1
			or names["openq5_vectors"] % 512):
		raise ValueError("Invalid Cortex-M3 entry or unaligned vector table")
	entries = {name: names[name] & ~1 for name in owners}
	if copy and names.get("__aeabi_memcpy") != names["q5_copy_bytes"]:
		raise ValueError("The ARM runtime copy must use the tested forward copy")
	return sections, entries, imports
