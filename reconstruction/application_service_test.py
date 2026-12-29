"""Exercise OpenQ5 replacements separately from the mapped function count."""
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from io import BytesIO
from struct import pack

from elftools.elf.elffile import ELFFile

import build
import card_controls_test
import card_job_test
import card_media_test
import card_workflow_test
import checked_recovery_test
import cold_job_test
import cold_start
import inspection_panel_test
import display_action_provider
import display_failed_selection
import display_file_list
import display_scan_service
import display_select_service
import display_serial_aliases
import display_busy_selection_provider
import display_dialog_provider
import display_hardware_mode
import display_identifier_model
import display_identifier_panel
import display_missing_recovery_provider
import display_recovery_action_combined
import display_recovery_choice
import display_recovery_eof_choice
import display_recovery_guard_checked
import display_selection_provider
import display_serial_recovery_held
import display_serial_recovery_overlap
import display_startup_mode_guard
import fatal_service_test
import grid_service_test as grid
import heater_profile_test
import heater_window_test
import inspection_memory_test
import inspection_mount_test
import panel_temperature_test
import profile_provider_test as profile
import recovery_cancel_test
import recovery_media_test
import recovery_name_limits
import recovery_service_test
import record_service_test
import rejected_upload_test
import sd_confirmation_test
import sd_provider_drain
import sd_provider_filter
import sd_provider_hold_recovery
import sd_provider_missing
import sd_provider_open_attempt
import sd_provider_ordinary_delete
import sd_provider_paths
import sd_provider_paused
import sd_provider_pending_controls
import sd_provider_prompt_closed
import sd_provider_record_errors
import sd_provider_reject_split
import sd_provider_reject_upload
import sd_provider_restore_fault
import sd_provider_retry
import sd_provider_root_retry
import sd_provider_saved_name
import sd_provider_scan_fault
import sd_provider_short_drain
import sd_provider_short_folder
import sd_provider_short_write
import sd_provider_stale_name
import sd_provider_stop_fault
import sd_provider_stop_guard
import sd_provider_stop_chain
import sd_release_priority
import sd_folder_selection
import sensor_override_test
import settings_direction_test
import settings_fault_test
import stop_upload_test
import stopped_writer_test
import simulated_board_test
import simulated_eof_test
import simulated_panel_test
import simulated_pin_test
import simulated_stop_test
import startup_service_test
import tuning_interrupt_test
import tuning_samples_test
import thermal_confirm_no_move
import thermal_confirm_restart
import thermal_display_settings
import thermal_early_sensor
import thermal_fatal_restart
import thermal_integer_policy
import thermal_provider_fatal
import thermal_provider_fields
import thermal_provider_missing
import thermal_sensor_repair
import thermal_settings_persistence
import thermal_settings_sensor_guard
import thermal_settings_staged
import thermal_settings_tune
import thermal_board_axes as axes
import thermal_board_config as thermal
import thermal_board_endstops as stops
import thermal_board_geometry as geometry
import thermal_board_motors as motors
import thermal_board_power as power
from board_link import RESET_COUNTS
from machine import require
from provider_test import REPLACEMENT
from service_coverage import check_replacements, provider_site
from sd_profile import read_config
from sd_record_service import DRAIN_RECORD
from thermal_board_serial import WIFI

FIELDS = (*thermal.FIELDS, *axes.FIELDS, *geometry.FIELDS, *stops.FIELDS, *motors.FIELDS, *power.FIELDS, WIFI)


def check_fields(sections, entries, provider, data, source):
	ui, mirror, changed, events = profile.test_card(sections, entries, provider, data)
	for field in FIELDS:
		want = field.packed(getattr(field, source))
		require(ui[field.ui:field.ui+len(want)] == want, field.key, source)
	# Compare the retained state of the known tail with the test that
	# isolates it. The added fields affect only startup RAM.
	return mirror, changed, events


def reader(sections, entries, data):
	elf = ELFFile(BytesIO((build.OUT/build.SERVICE_MAIN.with_suffix(".elf").name).read_bytes()))
	provider = build.symbols(elf)["openq5_resume"] & ~1
	require(len({f.key for f in FIELDS}) == len(FIELDS))
	sample = "".join(f">{f.key} {f.sample} # test\r\n" for f in FIELDS).encode()
	cases = [(sample, "sample")] + ([(data, "profile")] if data is not None else [])
	for content, kind in cases:
		retained = check_fields(sections, entries, provider, content, kind)
		require(retained == profile.test_card(*tail_inputs(), content)[1:], "Unexpected persistence", kind)
	# Keep complete keys and valid scalar inputs. Later invalid records
	# must leave the preceding valid values unchanged.
	edge = (b">DRIVE_SYSTEM:3\n>DRIVE_SYSTEM_extra 0\n>DRIVE_SYSTEM -1\n>DRIVE_SYSTEM 256\n"
		b">ZAXIS_STEPS_PER_MM 81.5\n>ZAXIS_STEPS_PER_MM 80mm\n>ZAXIS_STEPS_PER_MM inf\n"
		b">X_HOME_DIR -1\n>X_HOME_DIR -129\n>X_HOME_DIR 128\n"
		b">cfg_filament_load_speed 720\n>cfg_filament_load_speed 4294967296\n"
		b">YAXIS_STEPS_PER_MM 82.5\n>YAXIS_STEPS_PER_MM\t83.25")
	ui, mirror, changed, events = profile.test_card(sections, entries, provider, edge)
	require(ui[0x220] == 3 and ui[0x298] == 255 and not changed and not events)
	require(ui[0x22c:0x234] == pack("<ff", 83.25, 81.5) and ui[0xa0:0xa4] == pack("<I", 720))
	require(not any(mirror))
	return len(FIELDS)


def tail_inputs():
	# Read the independently linked tail fixture from the same build.
	elf = ELFFile(BytesIO((build.OUT/profile.ProfileBoard.executable).read_bytes()))
	names = build.symbols(elf)
	sections = {s["sh_addr"]: s.data() for s in elf.iter_sections() if s["sh_flags"] & 2 and s.data_size}
	entries = {k: v & ~1 for k, v in names.items() if k.startswith("q5_")}
	return sections, entries, names["openq5_resume"] & ~1


def identifier_image(folder):
	elf = ELFFile(BytesIO((folder/"application_services.elf").read_bytes()))
	address = build.symbols(elf)["openq5_identifier_encode"] & ~1
	sections = {s["sh_addr"]: s.data() for s in elf.iter_sections() if s["sh_flags"] & 2 and s.data_size}
	return sections, address


def identifier(sections, entries):
	code, address = identifier_image(build.OUT)
	require(code == sections)
	return display_identifier_model.verify(code, address)


def reference_identifier(pair):
	# Keep the separate encoder out of the verified function counts.
	return display_identifier_model.reference(pair, *identifier_image(build.OUT/"guarded"))


def guarded_grid(sections, entries, directory):
	data = read_config(directory) if directory is not None else None
	return grid.layouts(sections, entries, data)


def settings(sections, entries, directory):
	data = read_config(directory) if directory is not None else None
	fields = reader(sections, entries, data)
	b = grid.boot(sections, entries, None, delta=False)
	grid.check_motion(b, (78.74, 78.74, 400, 90), 150)
	override = (b">DRIVE_SYSTEM 3\n>ZAXIS_STEPS_PER_MM 81.5\n"
		b">EXT0_STEPS_PER_MM 320\n>MIN_EXTRUDER_TEMP 180\n")
	b = grid.boot(sections, entries, override, delta=True)
	grid.check_motion(b, (81.5, 81.5, 81.5, 320), 180)
	layouts = grid.layouts(sections, entries, data)
	return dict(fields=fields, layouts=layouts)


# Each test has its own reset state and emulated media. All workers read
# the same already linked images. No worker compiles or updates a reference.
CASES = {
	"directions": settings_direction_test.normal,
	"stop_chain": sd_provider_stop_chain.verify,
	"ordinary_delete": sd_provider_ordinary_delete.verify,
	"card_media": card_media_test.verify,
	"card_controls": card_controls_test.verify,
	"card_workflow": card_workflow_test.verify,
	"file_list": display_file_list.verify,
	"stop_upload": stop_upload_test.verify,
	"rejected_upload": sd_provider_reject_upload.verify,
	"split_upload": sd_provider_reject_split.verify,
	"sensor_fields": thermal_settings_sensor_guard.verify,
	"sensor_tuning": thermal_settings_tune.verify,
	"no_lift": thermal_provider_fatal.verify,
	"fatal_restart": thermal_fatal_restart.verify,
	"display_fields": thermal_display_settings.verify,
	"stop_retry": sd_provider_stop_guard.verify,
	"upload_during_job": rejected_upload_test.verify,
	"missing_recovery": display_missing_recovery_provider.verify,
	"retry": sd_provider_retry.run,
	"record_errors": sd_provider_record_errors.verify,
	"drain": sd_provider_drain.verify,
	"short_drain": sd_provider_short_drain.verify,
	"short_write": sd_provider_short_write.verify,
	"filter": sd_provider_filter.verify,
	"short_folder": sd_provider_short_folder.verify,
	"root_retry": sd_provider_root_retry.verify,
	"scan_fault": sd_provider_scan_fault.verify,
	"settings": settings,
	"field_inputs": thermal_provider_fields.verify,
	"integers": thermal_integer_policy.verify,
	"staged_settings": thermal_settings_staged.verify,
	"settings_faults": settings_fault_test.verify,
	"requests": card_job_test.verify,
	"recovery": recovery_service_test.verify,
	"restore_fault": sd_provider_restore_fault.verify,
	"paths": sd_provider_paths.exercise,
	"paused": sd_provider_paused.run,
	"missing": sd_provider_missing.check,
	"record": record_service_test.verify,
	"fatal": fatal_service_test.verify,
	"actions": display_action_provider.verify,
	"selection": display_selection_provider.verify,
	"busy": display_busy_selection_provider.verify,
}

# Keep the earlier service policies executable. Do not mix their counts
# with the current link or with tests of the mapped original callers.
BASELINE = {
	"open_attempt": sd_provider_open_attempt.verify,
	"missing_recovery": partial(display_missing_recovery_provider.verify, panel_guards=False),
	"unknown_keys": thermal_provider_missing.verify,
	"early_writes": thermal_settings_persistence.verify,
	"close_fault": thermal_settings_staged.baseline,
	"stop_fault": sd_provider_stop_fault.verify,
	"actions": display_action_provider.verify,
	"dialogs": display_dialog_provider.verify,
	"selection": partial(display_selection_provider.verify, panel_guards=False),
	"busy": partial(display_busy_selection_provider.verify, panel_guards=False),
}
CONFIRM = {
	"serial_overlap": partial(display_serial_recovery_overlap.verify, check_recovery=False),
	"confirmed_eof": display_recovery_eof_choice.verify,
	"no_move": thermal_confirm_no_move.verify,
	"fatal_restart": thermal_confirm_restart.verify,
	"choices": display_recovery_choice.verify,
	"recovery": partial(recovery_service_test.verify, confirm_recovery=True),
}
CHECKED = {
	"pending_controls": sd_provider_pending_controls.exercise,
	"serial_overlap": partial(display_serial_recovery_overlap.verify, check_recovery=True),
	"confirmed_guard": display_recovery_guard_checked.verify,
	"checked_seeks": checked_recovery_test.verify,
	"choices": display_recovery_choice.verify,
	"no_move": thermal_confirm_no_move.verify,
	"fatal_restart": thermal_confirm_restart.verify,
}
# The combined link keeps the sensor, recovery and display changes
# together. Also check the earlier recovery policy on its own above.
GUARDED = {
	"prompt_held": sd_provider_hold_recovery.exercise,
	"prompt_closed": sd_provider_prompt_closed.exercise,
	"stale_name": sd_provider_stale_name.exercise,
	"released_prompt": display_recovery_action_combined.verify,
	"unprotected_media": partial(recovery_media_test.verify, protect=False),
	"hardware_test": display_hardware_mode.verify,
	"serial_held": display_serial_recovery_held.verify,
	"sensor_repair": thermal_sensor_repair.verify,
	"sensor_override": sensor_override_test.verify,
	"early_sensor": thermal_early_sensor.verify,
	"identifier": identifier,
	"identifier_panel": display_identifier_panel.verify,
	"confirmed_guard": display_recovery_guard_checked.verify,
	"checked_seeks": checked_recovery_test.verify,
	"recovery": partial(recovery_service_test.verify, confirm_recovery=True),
	"no_move": thermal_confirm_no_move.verify,
	"fatal_restart": thermal_confirm_restart.verify,
	"settings": guarded_grid,
	"upload_during_job": rejected_upload_test.verify,
}
# Compare each policy with the preceding behavior. The two programs in
# the temperature test differ only in how they draw the temperature.
PROTECTED = {
	"name_limits": recovery_name_limits.verify,
	"saved_name": sd_provider_saved_name.exercise,
	"cancel_retry": recovery_cancel_test.verify,
	"media": partial(recovery_media_test.verify, protect=True),
	"diagnostics": display_startup_mode_guard.verify,
	"temperature": partial(panel_temperature_test.verify, corrected=True),
}
SUITES = {
	"board_simulation": {**simulated_board_test.TESTS, "completion_boundary": simulated_eof_test.verify,
		"directions": settings_direction_test.verify, "stopped_writer": stopped_writer_test.verify},
	"print_panel": {**simulated_panel_test.TESTS, "stopped_writer": stopped_writer_test.verify},
	"services": CASES, "baseline": BASELINE, "confirm": CONFIRM, "checked": CHECKED, "guarded": GUARDED,
	"previous_screen": {"temperature": partial(panel_temperature_test.verify, corrected=False)},
	"protected": PROTECTED, "cold": {"boot": cold_start.verify, "directions": settings_direction_test.verify},
	"inspection": {"file": cold_job_test.verify},
	"panel": {
		"routes": inspection_panel_test.routes,
		"read_failures": inspection_panel_test.failures,
		"sensors": inspection_panel_test.sensors,
		"serial": inspection_panel_test.serial,
		"filenames": inspection_panel_test.filenames,
		"held_touch": inspection_panel_test.held_touch,
		"slides": inspection_panel_test.slides,
		"confirmation_slides": inspection_panel_test.confirmation_slides,
		"calibration_edges": inspection_panel_test.calibration_edges,
		"filter_groups": inspection_panel_test.filter_groups,
		"mount": inspection_mount_test.verify,
		"idle_stops": inspection_panel_test.idle_stops,
		"directory_errors": inspection_panel_test.directory_errors,
		"memory": inspection_memory_test.measure,
	},
	"selection": {
		"select_service": display_select_service.verify,
		"serial_aliases": display_serial_aliases.verify,
		"failed_selection": display_failed_selection.verify,
		"scan_service": display_scan_service.verify,
		"confirmation": sd_confirmation_test.exercise,
		"folders": sd_folder_selection.exercise,
		"reader": sd_confirmation_test.previous_reader,
		"release": sd_release_priority.exercise,
		"early_tuning": tuning_samples_test.baseline,
	},
	"previous_control": {
		"paused_fault": simulated_stop_test.previous_fault,
	},
	"simulated": {
		"startup": startup_service_test.history,
		"heater_profiles": heater_profile_test.restart,
		"heater_edges": heater_window_test.edges,
		"heater_windows": heater_window_test.intervals,
		"sample_checks": tuning_samples_test.readiness,
		"new_window": tuning_samples_test.new_window,
		"pins": simulated_pin_test.verify,
		"reserved": simulated_pin_test.reserved,
		"release_timing": tuning_interrupt_test.verify,
		"tuning_faults": tuning_samples_test.faults,
		"tuning_runs": tuning_samples_test.completed,
		"waits": simulated_stop_test.blocked,
		"motion": simulated_stop_test.in_motion,
		"serial": simulated_stop_test.serial_input,
		"jobs": simulated_stop_test.files,
	},
}


def execute(variant, name, output, sections, entries, directory):
	saved = build.OUT
	build.OUT = output
	hits, drain = Counter(), Counter()
	board = {"runs": [], "commands": 0}

	def observe(machine, stage, pointer):
		# The drain routine has no known caller. Tests enter it with a
		# separate stack after reset. Do not mix its visits into the loop.
		target = drain if stage == DRAIN_RECORD else hits
		target[provider_site(machine, stage, pointer)] += 1

	token = REPLACEMENT.set(observe)
	resets = RESET_COUNTS.set(board)
	try:
		extra = (directory,) if name in ("settings", "field_inputs", "unknown_keys", "display_fields") else ()
		result = SUITES[variant][name](sections, entries, *extra)
	except Exception as exc:
		raise AssertionError(variant, name, "OpenQ5 service check failed") from exc
	finally:
		build.OUT = saved
		RESET_COUNTS.reset(resets)
		REPLACEMENT.reset(token)
	return result, hits, drain, (len(board["runs"]), board["commands"])


def alternate(archive, owners, name, **options):
	saved = build.OUT
	try:
		build.OUT = saved/name
		build.OUT.mkdir(exist_ok=True)
		code, entries, imports = build.link_test(archive, owners, application=True,
			provider=build.SERVICE_MAIN, **options)
		require(not imports and entries.keys() == owners.keys())
		return build.OUT, code, entries
	finally:
		build.OUT = saved


def guarded_link(archive, owners):
	return alternate(archive, owners, "guarded", confirm_recovery=True, check_recovery=True,
		check_sensors=True, hold_recovery=True, panel_identifier=True)


def emulator_links(archive, owners):
	return {
		"guarded": guarded_link(archive, owners),
		"protected": alternate(archive, owners, "protected", **cold_start.GUARDS, panel_temperatures=True),
		"selection": alternate(archive, owners, "selection", **cold_start.GUARDS,
			panel_temperatures=True, guard_selection=True),
		"simulated": alternate(archive, owners, "simulated", **cold_start.GUARDS,
			panel_temperatures=True, stop_guard=True, guard_selection=True, check_samples=True),
		"board_simulation": alternate(archive, owners, "board_simulation", **simulated_board_test.OPTIONS),
		"print_panel": alternate(archive, owners, "print_panel", **simulated_panel_test.PANEL_OPTIONS),
		"cold": alternate(archive, owners, "cold", **cold_start.GUARDS, cold_start=True),
		"inspection": alternate(archive, owners, "inspection", **cold_start.GUARDS, cold_start=True, inspect_job=True),
		"panel": alternate(archive, owners, "panel", **cold_start.GUARDS,
			cold_start=True, inspect_job=True, guard_selection=True, inspection_panel=True),
	}


def verify(archive, owners, sections, entries, directory=None, jobs=1):
	links = {
		"services": (build.OUT, sections, entries),
		"baseline": alternate(archive, owners, "baseline", panel_guards=False,
			staged_settings=False, display_fields=False, reject_uploads=False),
		"confirm": alternate(archive, owners, "confirm", confirm_recovery=True),
		"checked": alternate(archive, owners, "checked", confirm_recovery=True, check_recovery=True),
		"previous_screen": alternate(archive, owners, "previous_screen", **cold_start.GUARDS),
		"previous_control": alternate(archive, owners, "previous_control", **cold_start.GUARDS,
			panel_temperatures=True, stop_guard=True, guard_selection=True),
		**emulator_links(archive, owners),
	}
	args = {(variant, name): (*links[variant], directory)
		for variant, cases in SUITES.items() for name in cases}
	if jobs == 1:
		checks = {key: execute(*key, *spec) for key, spec in args.items()}
	else:
		with ProcessPoolExecutor(max_workers=min(jobs, len(args))) as pool:
			work = {key: pool.submit(execute, *key, *spec) for key, spec in args.items()}
			# The pool waits for every test. Report all failures from this run.
			failures = [error for task in work.values() if (error := task.exception()) is not None]
			if failures:
				raise BaseExceptionGroup("OpenQ5 service checks failed", failures)
			checks = {key: future.result() for key, future in work.items()}
	hits, drain = Counter(), Counter()
	results = {variant: {} for variant in SUITES if variant != "services"}
	results["completed"] = {}
	for (variant, name), (info, visits, separate, completed) in checks.items():
		results["completed"].setdefault(variant, {})[name] = completed
		if variant != "services":
			results[variant][name] = info
			continue
		hits.update(visits)
		drain.update(separate)
		if name == "settings":
			results.update(info)
		else:
			results[name] = info
	with (links["services"][0]/"application_services.elf").open("rb") as program:
		symbols = build.symbols(ELFFile(program))
	results["replacements"] = check_replacements(symbols, hits, drain)
	return dict(**results, visits=hits, drain_visits=drain)
