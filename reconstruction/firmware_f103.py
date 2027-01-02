# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Link the native OpenQ5 application for the two installed USB1 slots.

Only the emulator starts the monitor built here. No SD installer is made.
"""
from pathlib import Path
import sys
import zlib

import build
from diagnostic_f103 import RAM, SOURCE, STACK, check, digest, inspect
import usb_f103 as usb

OUT = Path("build/openq5-f103")
CONTROL = OUT/"controller"
TIMED = OUT/"timed"
NEXT = OUT/"dev06"
DESCENT = OUT/"dev07"
SENSING = OUT/"dev08"
REFERENCE = OUT/"dev09"
INDEPENDENT = OUT/"dev10"
FULL_HOME = OUT/"dev11"
CONTACT = OUT/"dev12"
TWO_PASS = OUT/"dev13"
PREHOME = OUT/"dev14"
CENTER = OUT/"dev15"
GRID_BOARD = OUT/"dev16"
GRID_TEN = OUT/"dev17"
FAST_PROBE = OUT/"dev18"
EDGE_HOME = OUT/"dev19"
RELAXED = OUT/"dev20"
MINUTE = OUT/"dev21"
RINGS = OUT/"dev22"
FULL_SPEED = OUT/"dev23"
BUTTONS = OUT/"dev24"
HEATED = OUT/"dev25"
HOTEND = OUT/"dev26"
FEED = OUT/"dev27"
LIVE = OUT/"dev28"
LONG_FEED = OUT/"dev29"
CLEAN = OUT/"dev29c"
NATIVE = Path("firmware/f103")
MONITOR = "2f65388d29050e029edfe6f3f28c4099738e38dda6c561081ebdfec14a8b73ff"
SOURCES = (
	NATIVE/"startup.S", *(s for s in usb.COMMON if s.name not in ("port.c", "entry.S")),
	SOURCE/"monitor.c", SOURCE/"card.c",
	*(NATIVE/name for name in ("main.c", "serial.c", "eeprom.c", "machine_profile.c",
		"adc.c", "display.c", "commands.c", "storage.c", "profile.c", "survey.c",
		"delta.c", "path.c", "bench.c")),
	*(build.SRC/name for name in ("sd_file.c", "sd_list.c", "sd_fat.c", "sd_name.c")),
)

# Keep the USB1 monitor and the reviewed DEV-03 application reproducible.
# DEV-04 includes the interpreter but has no supervised output routine.
CONTROL_SOURCES = tuple(p for p in SOURCES if p.name != "card.c")+tuple(
	NATIVE/(name+".c") for name in ("card_session", "controller", "preview", "executor",
		"program_file", "gcode", "travel", "feed", "homing", "level", "heat_profile", "temperature"))


TIMED_SOURCES = CONTROL_SOURCES+tuple(
	NATIVE/(name+".c") for name in ("pulse_queue", "pulse_clock", "timing"))


TARGETS = {
	3: (OUT, SOURCES),
	4: (CONTROL, CONTROL_SOURCES),
	5: (TIMED, TIMED_SOURCES),
	6: (NEXT, TIMED_SOURCES+(NATIVE/"override.c", NATIVE/"arc.c")),
	7: (DESCENT, TIMED_SOURCES+(NATIVE/"override.c", NATIVE/"arc.c")),
	8: (SENSING, TIMED_SOURCES+(NATIVE/"override.c", NATIVE/"arc.c")),
	9: (REFERENCE, TIMED_SOURCES+(NATIVE/"override.c", NATIVE/"arc.c", NATIVE/"reference.c")),
	10: (INDEPENDENT, TIMED_SOURCES+(NATIVE/"override.c", NATIVE/"arc.c", NATIVE/"reference.c")),
	11: (FULL_HOME, TIMED_SOURCES+(NATIVE/"override.c", NATIVE/"arc.c", NATIVE/"reference.c")),
	12: (CONTACT, TIMED_SOURCES+(NATIVE/"override.c", NATIVE/"arc.c", NATIVE/"reference.c")),
	13: (TWO_PASS, TIMED_SOURCES+(NATIVE/"override.c", NATIVE/"arc.c", NATIVE/"reference.c")),
	14: (PREHOME, TIMED_SOURCES+(NATIVE/"override.c", NATIVE/"arc.c", NATIVE/"reference.c")),
	15: (CENTER, TIMED_SOURCES+(NATIVE/"override.c", NATIVE/"arc.c", NATIVE/"reference.c", NATIVE/"center.c")),
	16: (GRID_BOARD, TIMED_SOURCES+(NATIVE/"override.c", NATIVE/"arc.c", NATIVE/"reference.c",
		NATIVE/"center.c", NATIVE/"grid_route.c", NATIVE/"grid_cycle.c")),
	17: (GRID_TEN, TIMED_SOURCES+(NATIVE/"override.c", NATIVE/"arc.c", NATIVE/"reference.c",
		NATIVE/"center.c", NATIVE/"grid_route.c", NATIVE/"grid_cycle.c")),
	18: (FAST_PROBE, TIMED_SOURCES+(NATIVE/"override.c", NATIVE/"arc.c", NATIVE/"reference.c",
		NATIVE/"center.c", NATIVE/"grid_route.c", NATIVE/"grid_cycle.c", NATIVE/"bench_clock.c")),
}
TARGETS[19] = (EDGE_HOME, TARGETS[18][1])
TARGETS[20] = (RELAXED, TARGETS[19][1])
TARGETS[21] = (MINUTE, TARGETS[20][1])
TARGETS[22] = (RINGS, TARGETS[21][1]+(NATIVE/"rings.c", NATIVE/"adc_dma.c"))
TARGETS[23] = (FULL_SPEED, TARGETS[22][1])
TARGETS[24] = (BUTTONS, TARGETS[23][1])
TARGETS[25] = (HEATED, TARGETS[24][1]+(NATIVE/"bed_control.c",))
TARGETS[26] = (HOTEND, TARGETS[25][1]+(NATIVE/"hotend_control.c",))
TARGETS[27] = (FEED, TARGETS[26][1]+(NATIVE/"feed_control.c",))
TARGETS[28] = (LIVE, TARGETS[27][1])
TARGETS[29] = (LONG_FEED, TARGETS[28][1])


def application(revision, *, clean=False):
	objects = []
	directory, sources = TARGETS[revision]
	if clean:
		check(revision == 29)
		directory = CLEAN
	for path in sources:
		obj = directory/("native-"+path.stem+".o")
		flags = build.FLAGS[:4] if path.suffix == ".S" else (
			*build.FLAGS, "-mllvm", "-enable-machine-outliner=never",
			"-mno-unaligned-access", "-ffunction-sections", "-fdata-sections", "-fstack-usage",
			"-DOPENQ5_NATIVE", "-DOPENQ5_FILE_PANEL")
		flags = (*flags, f"-DOPENQ5_REVISION={revision}")
		if clean:
			flags = (*flags, "-DOPENQ5_CLEAN")
		if revision >= 4:
			flags = (*flags, "-DOPENQ5_CONTROLLER")
		if revision >= 5:
			flags = (*flags, "-DOPENQ5_TIMED")
		if revision >= 6:
			flags = (*flags, "-DOPENQ5_OVERRIDES", "-DOPENQ5_ARCS")
		if revision in (7, 8):
			flags = (*flags, "-DOPENQ5_DESCENT")
		if revision >= 9:
			flags = (*flags, "-DOPENQ5_REFERENCE", "-DOPENQ5_BUFFERED")
		build.zig("clang", *flags, "-c", path, "-o", obj)
		objects.append(obj)
	return objects


def images(rebuild=False, *, controller=False, timed=False, revision=None, clean=False):
	if revision is None:
		revision = 5 if timed else 4 if controller else 3
	else:
		check(not controller and not timed and revision in TARGETS, "Unknown or conflicting board version")
	controller, timed = revision >= 4, revision >= 5
	directory, _ = TARGETS[revision]
	if clean:
		check(revision == 29)
		directory = CLEAN
	original = usb.OUT
	try:
		usb.OUT = directory
		if rebuild:
			directory.mkdir(parents=True, exist_ok=True)
			usb.link("boot", usb.compile_objects("boot", usb.COMMON))
			objects = application(revision, clean=clean)
			for name in usb.SLOTS:
				usb.link(name, objects)
		boot, _, _ = inspect((directory/"boot.elf").read_bytes())
		check(digest(boot) == MONITOR, "Monitor differs from USB1")
		raw, slots, names = usb.images()
		for name, data in slots.items():
			_, syms = usb.unpack_slot((directory/(name+".elf")).read_bytes(), name)
			check(("q5_tim2_irq" in syms) == timed)
			if timed:
				check({"q5_timing_service", "q5_clock_at", "q5_pulses_allow", "q5_timing_cancel"} <= syms.keys())
			check(("q5_arc_setup" in syms) == (revision >= 6))
			check(("q5_override_set" in syms) == (revision >= 6))
			if controller:
				check({"q5_exec_tick", "q5_level_tick", "q5_home_tick", "q5_feed_next",
					"q5_heat_settings", "q5_heat_sample", "q5_stream_pump", "q5_preview_step",
					"q5_job_open", "q5_sim_command"} <= syms.keys(), "Missing controller service")
				bench = {"q5_bench_request", "q5_bench_screen", "q5_bench_prompt",
					"q5_bench_running", "q5_bench_exit"}
				check(("q5_cold_pair" in syms) == (revision == 7))
				for symbol in ("q5_bench_sense", "q5_cold_window"):
					check((symbol in syms) == (revision >= 8))
				check((b"BENCH SENSE\0" in data) == (revision >= 8))
				check((b"SIM QUEUE?\0" in data) == (revision >= 9))
				check((b"SIM MAP?\0" in data) == (revision >= 9))
				if revision >= 7:
					check(bench <= syms.keys() and b"BENCH WATCH\0" in data)
					check((b"BENCH DESCEND\0" in data) == (revision in (7, 8)))
					check((b"BENCH CENTER\0" in data) == (revision >= 15))
					check(("q5_center_tick" in syms) == (revision >= 15))
					check((b"BENCH GRID\0" in data) == (revision >= 16))
					check(("q5_grid_tick" in syms) == (revision >= 16))
					check(("q5_grid_home" in syms) == (revision >= 19), "Unexpected grid homing limits")
					check((b"ADC DIFFERENCE\0" in data) == (8 <= revision < 19), "Unexpected difference stop")
					check((b"ADC WINDOW\0" in data) == (8 <= revision < 20), "Unexpected short temperature stop")
					for symbol in ("q5_adc_dma", "q5_dma_sense", "q5_rings_arm", "q5_rings_point", "q5_rings_height"):
						check((symbol in syms) == (revision >= 22), "Unexpected DMA or ring service", symbol)
					for label in (b"ADC DMA?\0", b"BENCH RINGS\0", b"PROBE 208 POINTS\0"):
						check((label in data) == (revision >= 22), "Unexpected DMA or ring label", label)
					check(("q5_bench_report_clock" in syms) == (revision >= 23), "Unexpected clock report")
					check((b"CLOCK HSE PLL9 CFGR:\0" in data) == (revision >= 23), "Unexpected clock label")
					for label in (b"BENCH CHECKBED\0", b"BENCH HOTRINGS\0"):
						check((label in data) == (revision >= 25), "Unexpected heater request", label)
					check(("q5_bed_update" in syms) == (revision >= 25), "Unexpected bed regulator")
					for label in (b"BENCH FANCHECK\0", b"BENCH HOTEND\0"):
						check((label in data) == (revision >= 26), "Unexpected fan or nozzle request", label)
					check((b"NOZZLE 60 THEN 215 C\0" in data) == (26 <= revision < 28))
					for label in (b"NOZZLE / 215 C\0", b"TARGET 215 C\0", b"FEED DONE\0"):
						check((label in data) == (revision >= 28), "Unexpected live panel label", label)
					check(("q5_bench_live" in syms) == (revision >= 28), "Unexpected live thermal display")
					for symbol in ("q5_hotend_start", "q5_hotend_tick"):
						check((symbol in syms) == (revision >= 26), "Unexpected nozzle regulator", symbol)
					for label in (b"BENCH FEED\0", b"FEED 1 MM / 215 C\0", b"FEED STEPS:\0"):
						check((label in data) == (revision >= 27), "Unexpected extruder test", label)
					for label in (b"BENCH FEED10\0", b"FEED 10 MM / 215 C\0", b"FEED 10 MM\0"):
						check((label in data) == (revision >= 29), "Unexpected long feed", label)
					check((b"BENCH CLEAN\0" in data) == (clean or revision >= 30), "Unexpected USB cleaning mode")
					check((b"WAIT USB CLEAN\0" in data) == (clean or revision >= 30), "Unexpected cleaning handshake")
					for symbol in ("q5_feed_check_next", "q5_feed_record", "q5_saved_feed_min"):
						check((symbol in syms) == (revision >= 27), "Unexpected feed controller", symbol)
					if revision >= 24:
						check(b"PANEL CANCEL\0" in data and b"PANEL READ\0" in data, "Missing panel stop")
						check(not any(s in data for s in (b"PANEL HELD\0", b"PANEL SHORT HOLD\0", b"PANEL RETOUCH\0")),
							"Stray panel input can still end the prompt")
					if revision >= 20:
						failure = b"ADC DMA\0" if revision >= 22 else b"ADC TIMEOUT\0"
						check(b"ADC RAIL\0" in data and failure in data
							and b" LAGUS \0" in data, "Missing fault or timing report")
					for symbol in ("q5_bench_fast_clock", "q5_bench_elapsed", "q5_bench_can_step", "q5_bench_did_step",
							"q5_bench_report_time", "q5_fast_step_period", "q5_report_speeds"):
						check((symbol in syms) == (revision >= 18), "Unexpected fast motion entry", symbol)
					for symbol in ("q5_grid_period", "q5_level_probe_sent", "q5_probe_begin", "q5_probe_period",
							"q5_probe_poll", "q5_probe_tick"):
						check((symbol in syms) == (revision >= 17), "Unexpected probe entry", symbol)
					for text in (b"PROBE 10 X 10\0", b" FIRST:\0", b"CENTER REPEAT\0", b"GRID REPEAT\0"):
						check((text in data) == (revision >= 17), "Unexpected paired contact message", text)
					check((b"PROBE 5 X 5\0" in data) == (revision == 16))
					check((b"BENCH REFERENCE\0" in data) == (revision >= 9))
					check((b"MAX UP MM   X 8   Y 16   Z 4\0" in data) == (revision == 10))
					check((b"EACH TOWER STOPS AT ITS OWN SWITCH\0" in data) == (11 <= revision <= 12))
					check((b"TWO PASS HOME\0" in data) == (revision >= 13))
					check((b"TRAVEL\0" in data) == (revision >= 13))
					check((b"NEW CONTACT\0" in data) == (9 <= revision < 12))
					for name_ref in ("q5_reference_start", "q5_reference_tick", "q5_reference_report"):
						check((name_ref in syms) == (revision >= 9))
					check(all(word not in data for word in (b"BENCH LOWER", b"BENCH NOZZLE", b"BENCH BED", b"HEAT US")))
				else:
					check(not bench & syms.keys(), "Output test present")
			else:
				check("q5_bench_request" in syms)
			check({"q5_delta_setup", "q5_path_next", "q5_dda_next",
				"q5_decode_settings", "q5_grid_point", "q5_usart3_irq", "q5_file_read", "openq5_next_entry", "q5_sense", "q5_request", "q5_stop"} <= syms.keys())
			check(not {"q5_file_write", "diag02_main", "diag02_temperatures"} & syms.keys())
			# The recovered FAT reader can flush a dirty window. The only
			# linked implementation must be "movs r0, #4; bx lr" (protected).
			offset = (syms["q5_disk_write"] & ~1) - usb.SLOTS[name] - usb.PREFIX
			check(data[offset:offset+4] == bytes.fromhex("04207047"), "Unexpected SD write implementation")
			print(f"{name}: {len(data)}/{usb.SIZE-usb.PREFIX} bytes, "
				f"{syms['__bss_end']-RAM} BSS, {STACK-syms['__bss_end']} stack space, "
				f"CRC {zlib.crc32(data):08X}, SHA-256 {digest(data)}", flush=True)
		return raw, slots, names
	finally:
		usb.OUT = original


if __name__ == "__main__":
	check(len(sys.argv) == 1)
	images(True)
